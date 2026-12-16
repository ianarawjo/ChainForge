from typing import Protocol, Optional, Dict, List, Literal, Union, Any, TypedDict
import inspect
import math
import numbers

"""
    OpenAI chat message format typing
"""
class ChatMessage(Dict):
    """ A single message, in OpenAI chat message format. """
    role: str
    content: str
    name: Optional[str]
    function_call: Optional[Dict]

ChatHistory = List[ChatMessage]


class ProviderReply(TypedDict, total=False):
    """
    What a custom model provider can return for a response, instead of just its
    text: the text, plus whatever the provider knows about the response, under
    the names ChainForge uses for them. ChainForge shows these as it does for
    its built-in providers (on the response, in the Inspector, and as values the
    Vis Node can plot). Only the response itself is needed, as `text` or, for a
    model that makes images, `image`; leave out (or set to None) what you don't
    know.

    For example, from a server that reports its token counts and timings:

        return {"text": reply["response"],
                "input_tokens": reply["prompt_eval_count"],
                "output_tokens": reply["eval_count"],
                "latency_ms": reply["total_duration"] / 1e6}

    Without `latency_ms`, a response's latency is ChainForge's timing of the
    call, which includes the trip to and from the server. Speed (tokens per
    second) is worked out from `output_tokens` and the latency.
    """
    text: str  # the response (this, or `image`, is required)
    image: str  # an image the model made, base64-encoded (e.g. a PNG), in place of `text`
    reasoning: str  # a reasoning model's "thinking", shown apart from the response
    input_tokens: int  # tokens in the prompt
    output_tokens: int  # tokens generated, including any reasoning
    latency_ms: float  # how long the request took on the server, in milliseconds
    ttft_ms: float  # time before the first output token, in milliseconds
    decode_tokens_per_s: float  # generation speed, not counting reading the prompt
    cost_usd: float  # what the request cost, in US dollars
    energy_wh: float  # the energy the request used, as measured on the server, in Wh
    energy_noise_wh: float  # how far off energy_wh could be, in Wh (with energy_wh only)
    energy_other_gpu_use: List[str]  # other programs that used the GPU meanwhile (e.g. ["ComfyUI"]),
                                     # whose energy is in energy_wh; [] if the server checked and found none


# The fields a ProviderReply can have (the front end reads the same names:
# PROVIDER_REPORTED_STATS in react-server/src/backend/responseStats.ts, with
# "text" and "reasoning")
PROVIDER_REPLY_FIELDS = tuple(ProviderReply.__annotations__)
_NUMBER_FIELDS = tuple(f for f in PROVIDER_REPLY_FIELDS
                       if f not in ("text", "image", "reasoning", "energy_other_gpu_use"))


def _number(value: Any, where: str) -> float:
    if isinstance(value, bool) or not isinstance(value, numbers.Real) \
            or not math.isfinite(value) or value < 0:
        raise ValueError(f'"{where}" should be a number, 0 or more (got {value!r}).')
    return int(value) if isinstance(value, numbers.Integral) else float(value)


def check_provider_reply(reply: Any) -> Union[str, Dict[str, Any]]:
    """
    A custom model provider's reply, checked: a string, an image
    ({"t": "img", "d": <base64>}), or a ProviderReply. A field set to None is
    taken as left out. Numbers are made plain floats and ints (e.g. from
    numpy), to send on as JSON.
    Raises ValueError, saying what's wrong, for anything else.
    """
    if isinstance(reply, str):
        return reply
    if not isinstance(reply, dict):
        raise ValueError(f"A custom provider returns a string, or a dict with the response's \"text\" "
                         f"(got {type(reply).__name__}).")
    # An image, as ChainForge's own image responses are (any other keys are ignored)
    if reply.get("t") == "img" and isinstance(reply.get("d"), str):
        return {"t": "img", "d": reply["d"]}
    unknown = [k for k in reply if k not in PROVIDER_REPLY_FIELDS]
    if unknown:
        raise ValueError(f"ChainForge doesn't know the field(s) {', '.join(map(repr, unknown))}. "
                         f"A reply can have: {', '.join(PROVIDER_REPLY_FIELDS)}.")
    text, image = reply.get("text"), reply.get("image")
    if (text is None) == (image is None):
        raise ValueError('A reply that\'s a dict needs the response, as "text" or (for an image) '
                         '"image": one of them, not both.')
    if text is not None and not isinstance(text, str):
        raise ValueError('"text" should be a string.')
    if image is not None:
        if not isinstance(image, str) or not image:
            raise ValueError('"image" should be the image, base64-encoded, as a string.')
        # A data URL is fine too: ChainForge keeps just its base64 data
        if image.startswith("data:") and ";base64," in image:
            image = image.split(";base64,", 1)[1]
    out: Dict[str, Any] = {"text": text} if text is not None else {"image": image}
    if reply.get("reasoning") is not None:
        if not isinstance(reply["reasoning"], str):
            raise ValueError('"reasoning" should be a string.')
        out["reasoning"] = reply["reasoning"]
    for field in _NUMBER_FIELDS:
        if reply.get(field) is not None:
            out[field] = _number(reply[field], field)
    if "energy_noise_wh" in out and "energy_wh" not in out:
        raise ValueError('"energy_noise_wh" is how far off "energy_wh" could be, so needs "energy_wh" too.')
    others = reply.get("energy_other_gpu_use")
    if others is not None:
        if not isinstance(others, (list, tuple)) or not all(isinstance(o, str) and o for o in others):
            raise ValueError('"energy_other_gpu_use" should be a list of program names, e.g. ["ComfyUI"].')
        if "energy_wh" not in out:
            raise ValueError('"energy_other_gpu_use" says what else is in "energy_wh", so needs "energy_wh" too.')
        out["energy_other_gpu_use"] = list(others)
    return out

class SettingsSchema(TypedDict, total=False):
    # react-jsonschema-form contract:
    # "settings" = JSON-Schema *properties* object, "ui" = uiSchema
    settings: Dict[str, Any]
    ui: Dict[str, Any]

Category = Literal["model", "retriever", "chunker"]


class CustomProviderProtocol(Protocol):
    """
        A Callable protocol to implement for custom model provider completions.
        See `__call__` for more details.
    """
    def __call__(self, 
                 prompt: str,
                 model: Optional[str], 
                 chat_history: Optional[ChatHistory],
                 **kwargs: Any) -> Union[str, ProviderReply]:
        """
          Define a call to your custom provider.

          Parameters:
           - `prompt`: Text to prompt the model. (If it's a chat model, this is the new message to send.)
           - `model`: The name of the particular model to use, from the CF settings window. Useful when you have multiple models for a single provider. Optional.
           - `chat_history`: Providers may be passed a past chat context as a list of chat messages in OpenAI format (see `chainforge.providers.ChatHistory`). 
                             Chat history does not include the new message to send off (which is passed instead as the `prompt` parameter).
           - `images`: Optional keyword argument containing a list of data URLs with image MIME types, for example
                       `data:image/png;base64,...`. Providers can accept `images=None` or read it from `kwargs`.
                       It may be omitted or empty for text-only prompts.
           - `kwargs`: Additional keyword arguments include `temperature` and provider-specific fields from
                       the provider's `settings_schema`.

          Returns the response's text, or a `ProviderReply`: a dict with the text and what
          the provider knows about the response (token counts, timings, energy), which
          ChainForge then shows as it does for its built-in providers.
        """
        pass

class CustomChunkerProtocol(Protocol):

#    A Callable protocol to implement for custom chunker provider completions..

    def __call__(self, text: str) -> List[str]:
        """
          Define a call to your custom chunker.

          Parameters:
           - `text`: A string of source text (e.g., a document or article) to be split into smaller segments.
          
          Returns:
           - A list of string chunks (typically paragraphs or sections) derived from the input text.
        """
        pass

class CustomRetrieverProtocol(Protocol):

#    A Callable protocol to implement for custom retriever provider completions.

    def __call__(self,
                 chunks: List[Dict[str, Any]],
                 queries: List[Union[str, Dict[str, Any]]],
                 settings: Dict[str, Any]) -> List[Dict[str, Any]]:
        """
          Define a call to your custom retriever.

          Parameters:
           - `chunks`: A list of document fragments (e.g., from a chunker) with metadata for context retrieval.
           - `queries`: A list of user queries or prompts, optionally with additional metadata.
           - `settings`: Dictionary of retrieval settings, such as similarity threshold or scoring method.
          
          Returns:
           - A list of retrieved chunks with associated metadata, typically ranked by relevance to each query.
        """
        pass

class ProviderEntry(TypedDict, total=False):
    name: str
    func: Any
    script_id: str
    emoji: str
    models: Optional[List[str]]
    rate_limit: Union[int, Literal["sequential"]]
    settings_schema: Optional[SettingsSchema]
    category: Category

"""
    A registry for custom providers
"""
class _ProviderRegistry:
    def __init__(self):
        self._registry: Dict[str, ProviderEntry] = {}   # TYPED
        self._curr_script_id = '0'
        self._last_updated: Dict[str, Optional[str]] = {}
    
    def set_curr_script_id(self, id: str):
        self._curr_script_id = id

    def register(self, cls_or_fn: Any, name: str, **kwargs):
        if not name or not isinstance(name, str):
            raise Exception("Cannot register custom provider: Name must be a non-empty string.")
        self._last_updated[name] = self._registry[name]["script_id"] if name in self._registry else None
        self._registry[name] = {
            "name": name,
            "func": cls_or_fn,
            "script_id": self._curr_script_id,
            **kwargs
        }

    def get(self, name: str) -> Optional[ProviderEntry]:
        return self._registry.get(name)

    def get_all(self) -> List[ProviderEntry]:
        return list(self._registry.values())

    def get_all_by_category(self, category: Category) -> List[ProviderEntry]:
        return [e for e in self._registry.values() if e.get("category") == category]

    def has(self, name: str) -> bool:
        return name in self._registry
    
    def remove(self, name: str):
        if self.has(name):
            del self._registry[name]
    
    def watch_next_registered(self):
        self._last_updated = {}
    
    def last_registered(self) -> Dict[str, Optional[str]]:
        return {k: v for k, v in self._last_updated.items()}


# Global instance of the registry.
ProviderRegistry = _ProviderRegistry()

def _ensure_params(fn: Any, required: List[str]) -> None:
    try:
        params = list(inspect.signature(fn).parameters)
    except (TypeError, ValueError):
        # skip strict check
        return
    missing = [p for p in required if p not in params]
    if missing:
        raise TypeError(f"{getattr(fn, '__name__', fn)} must define params: {', '.join(required)}")

def provider(name: str = 'Custom Provider', 
             emoji: str = '✨', 
             models: Optional[List[str]] = None, 
             rate_limit: Union[int, Literal["sequential"]] = "sequential",
             settings_schema: Optional[SettingsSchema] = None,
             category: Category = "model"):
    """
      A decorator for registering custom LLM provider methods or classes (Callables)
      that conform to `CustomProviderProtocol`.

      Parameters:
       - `name`: The name of your custom provider. Required. (Must be unique; cannot be blank.)
       - `emoji`: The emoji to use as the default icon for your provider in the CF interface. Required.
       - `models`: A list of models that your provider supports, that you want to be able to choose between in Settings window. 
                   If you're just calling a single model, you can omit this.
       - `rate_limit`: If an integer, the maximum number of simulatenous requests to send per minute. 
                   To force requests to be sequential (wait until each request returns before sending another), enter "sequential". Default is sequential.
       - `settings_schema`: a JSON Schema specifying the name of your provider in the ChainForge UI, the available settings, and the UI for those settings.
          The settings and UI specs are in react-jsonschema-form format: https://rjsf-team.github.io/react-jsonschema-form/. 
          
            Specifically, your `settings_schema` dict should have keys:

            ```
            {
              "settings": <JSON dict of the schema properties for your settings form, in react-jsonschema-form format (https://rjsf-team.github.io/react-jsonschema-form/docs/)>,
              "ui": <JSON dict of the UI Schema for your settings form, in react-jsonschema-form (see UISchema example here: https://rjsf-team.github.io/react-jsonschema-form/) 
            }
            ```

            You may look to adapt an existing schema from `ModelSettingsSchemas.js` in `chainforge/react-server/src/`,
            BUT with the following things to keep in mind:
             - the value of "settings" should just be the value of "properties" in the full schema 
             - don't include the 'shortname' property; this will be added by default and set to the value of `name`
             - don't include the 'model' property; this will be populated by the list you passed to `models` (if any)
             - the keynames of all properties of the schema should be valid as variable names for Python keyword args; i.e., no spaces

            Finally, if you want temperature to appear in the ChainForge UI, you must name your
            settings schema property `temperature`, and give it `minimum` and `maximum` values.  

            NOTE: Only `textarea`, `range`, and enum, and text input UI widgets are properly supported from `react-jsonschema-form`; 
            you can try other widget types, but the CSS may not display property. 
        - category: "model" | "retriever" | "chunker"
            Callable shapes:
            - category == "model":
                (prompt, model, chat_history, **kwargs) -> str | ProviderReply
            - category == "retriever":
                (chunks, queries, settings) -> List[...]
            - category == "chunker":
                (text) -> List[str]

    """
    def dec(cls: Union[CustomProviderProtocol, CustomChunkerProtocol, CustomRetrieverProtocol]):
        # Allow functions OR classes-with-__call__. A decorated class is
        # instantiated once here, so that what gets registered is the callable
        # instance rather than the class itself.
        if inspect.isclass(cls):
            try:
                fn = cls()
            except TypeError as e:
                raise TypeError(
                    f"Could not register custom provider '{name}': the decorated class "
                    f"{cls.__name__} must be constructible with no arguments (its __call__ "
                    f"receives the request parameters instead). Original error: {e}"
                ) from e
        else:
            fn = cls

        # Friendly signature check
        if category == "retriever":
            _ensure_params(fn, ["chunks", "queries", "settings"])
        elif category == "chunker":
            _ensure_params(fn, ["text"])
        # (we skip strict check for "model" to allow flexible kwargs)

        ProviderRegistry.register(
            fn, name=name, emoji=emoji, models=models,
            rate_limit=rate_limit, settings_schema=settings_schema,
            category=category,
        )
        return cls
    return dec
