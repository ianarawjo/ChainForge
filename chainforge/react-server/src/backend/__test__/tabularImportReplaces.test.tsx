/*
 * @jest-environment jsdom
 */

// Importing a file into the Tabular Data Node replaces the table, whatever
// columns it had.

jest.mock("react-plotly.js", () => ({ __esModule: true, default: () => null }));
jest.mock("plotly.js/dist/plotly", () => ({ __esModule: true, default: {} }));
jest.mock("../pyodide/exec-py", () => ({ execPy: () => undefined }));
jest.mock("@google/genai", () => ({ GoogleGenAI: jest.fn() }));
jest.mock("../../AiPopover", () => ({
  __esModule: true,
  AIGenReplaceTablePopover: () => null,
}));
jest.mock("../backend", () => ({
  __esModule: true,
  generatePrompts: async () => [],
  grabResponses: async () => [],
}));
const mockSetDataPropsForNode = jest.fn();
jest.mock("../../store", () => {
  const state: Record<string, unknown> = {
    edges: [],
    nodes: [],
    globalSettings: { aiSupport: false },
    setDataPropsForNode: (...args: unknown[]) =>
      mockSetDataPropsForNode(...args),
    inputEdgesForNode: () => [],
    pullInputData: () => ({}),
  };
  const noops: Record<string, () => undefined> = {};
  const store = new Proxy(state, {
    get: (target, key: string) =>
      key in target ? target[key] : (noops[key] ??= () => undefined),
  });
  const useStore = (select: (s: typeof store) => unknown) => select(store);
  useStore.getState = () => store;
  return { __esModule: true, default: useStore };
});

// eslint-disable-next-line import/first
import React from "react";
// eslint-disable-next-line import/first
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
// eslint-disable-next-line import/first
import { describe, expect, test } from "@jest/globals";
// eslint-disable-next-line import/first
import { ColorSchemeProvider, MantineProvider } from "@mantine/core";
// eslint-disable-next-line import/first
import { ReactFlowProvider } from "reactflow";
// eslint-disable-next-line import/first
import TabularDataNode from "../../TabularDataNode";

const node = (data: Record<string, unknown>) => (
  <ColorSchemeProvider colorScheme="light" toggleColorScheme={() => undefined}>
    <MantineProvider>
      <ReactFlowProvider>
        <TabularDataNode id="table-1" data={data as any} />
      </ReactFlowProvider>
    </MantineProvider>
  </ColorSchemeProvider>
);

/** Clicks Import data and "chooses" a file in the picker it opens. */
async function importFile(name: string, text: string) {
  let input: HTMLInputElement | undefined;
  const create = document.createElement.bind(document);
  const spy = jest.spyOn(document, "createElement").mockImplementation(((
    tag: string,
  ) => {
    const el = create(tag);
    if (tag === "input") {
      input = el as HTMLInputElement;
      input.click = () => undefined;
    }
    return el;
  }) as any);
  fireEvent.click(screen.getByText("Import data"));
  spy.mockRestore();
  const file = new File([text], name);
  Object.defineProperty(input, "files", { value: [file] });
  fireEvent.change(input as HTMLInputElement);
}

const lastColumns = () =>
  mockSetDataPropsForNode.mock.calls
    .at(-1)?.[1]
    .columns.map((c: any) => c.header);
const lastRows = () => mockSetDataPropsForNode.mock.calls.at(-1)?.[1].rows;

describe("importing a CSV into the Tabular Data Node", () => {
  test("replaces the default table", async () => {
    render(node({}));
    await importFile("a.csv", "name,age\nAda,36\nBo,40\n");
    await waitFor(() => expect(lastColumns()).toEqual(["name", "age"]));
    expect(lastRows()).toHaveLength(2);
  });

  test("replaces a table that already has columns", async () => {
    render(
      node({
        columns: [
          { header: "x", key: "c0" },
          { header: "y", key: "c1" },
        ],
        rows: [{ __uid: "r1", c0: "1", c1: "2" }],
      }),
    );
    await importFile("a.csv", "name,age,city\nAda,36,Rome\n");
    await waitFor(() => expect(lastColumns()).toEqual(["name", "age", "city"]));
    expect(lastRows()).toHaveLength(1);
    await waitFor(() => expect(screen.getByText("Ada")).toBeTruthy());
    expect(screen.queryByText("x")).toBeNull();
  });

  test("accepts an upper-case extension, e.g. from Excel or a download", async () => {
    render(
      node({
        columns: [{ header: "xx", key: "c0" }],
        rows: [{ __uid: "r1", c0: "1" }],
      }),
    );
    await importFile("DATA.CSV", "name,age\nAda,36\n");
    await waitFor(() => expect(lastColumns()).toEqual(["name", "age"]));
    await waitFor(() => expect(screen.getByText("Ada")).toBeTruthy());
  });
});
