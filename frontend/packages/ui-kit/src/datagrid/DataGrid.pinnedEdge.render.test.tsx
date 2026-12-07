// @vitest-environment jsdom
/// <reference types="node" />
// Node-only reads (the grid's stylesheet as text): Vite's `?raw` hands CSS
// to vitest as an empty module, so the file is read from disk.
import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MantineProvider } from "@mantine/core";
import { testTheme } from "../test/testTheme";
import { DataGrid } from "./DataGrid";
import type { GridColumnDef } from "./types";
import { FR_DATA_GRID_LABELS } from "../test/frenchLabels";

vi.mock("@tanstack/react-virtual", () => ({
  useVirtualizer: ({ count, estimateSize }: { count: number; estimateSize: () => number }) => {
    const size = estimateSize();
    return {
      getVirtualItems: () =>
        Array.from({ length: count }, (_, index) => ({ index, key: index, start: index * size, size })),
      getTotalSize: () => count * size,
      measure: () => {},
    };
  },
}));

// KAN-924 / KAN-940 — at 1135 px the stock grid's columns overflow sideways
// and the pinned row-menu column cut «48'500 km» to «48'5…» with no edge, so
// the cut read as the value. The scroll container now says which sides hide
// columns; the pinned column on that side then draws its edge and fades what
// passes beneath it. jsdom lays nothing out, so the widths are set by hand;
// the grid's own stylesheet is loaded into the document so the edge is read
// off the cell's computed style, not just its attributes.

beforeAll(() => {
  const style = document.createElement("style");
  style.textContent = readFileSync(resolve(dirname(fileURLToPath(import.meta.url)), "datagrid.css"), "utf8");
  document.head.appendChild(style);
});
afterEach(cleanup);

interface Row {
  id: string;
  name: string;
  km: string;
}
const columns: GridColumnDef<Row>[] = [
  { id: "id", header: "NUMÉRO", cell: ({ row }) => row.original.id, meta: { pinned: "left" } },
  { id: "name", header: "NOM", cell: ({ row }) => row.original.name, meta: { pinned: "left", width: 180 } },
  { id: "km", header: "KILOMÉTRAGE", cell: ({ row }) => row.original.km, meta: { align: "right" } },
];

function renderGrid({ selectable = false }: { selectable?: boolean } = {}) {
  render(
    <MantineProvider theme={testTheme}>
      <DataGrid<Row>
        columns={columns}
        rows={[{ id: "S-1", name: "Golf", km: "48'500 km" }]}
        getRowId={(r) => r.id}
        sort={[]}
        onSortChange={() => {}}
        density="default"
        loading={false}
        fetchingNextPage={false}
        hasNextPage={false}
        onLoadMore={() => {}}
        total={1}
        totalIsEstimate={false}
        isFiltered={false}
        labels={FR_DATA_GRID_LABELS}
        emptyState={{ icon: null, title: "", description: "" }}
        rowActions={() => ({ navigate: [{ label: "Ouvrir", icon: null, onClick: () => {} }] })}
        selection={
          selectable
            ? { selectedIds: new Set(), onSelectionChange: () => {}, selectAllLabel: "Tout", selectRowLabel: (r) => r.id }
            : undefined
        }
      />
    </MantineProvider>,
  );
  return screen.getByRole("table").parentElement as HTMLElement;
}

function layOut(element: HTMLElement, { scrollWidth, clientWidth, scrollLeft }: Record<string, number>) {
  Object.defineProperty(element, "scrollWidth", { configurable: true, value: scrollWidth });
  Object.defineProperty(element, "clientWidth", { configurable: true, value: clientWidth });
  element.scrollLeft = scrollLeft;
  fireEvent.scroll(element);
}

const cellOf = (text: string) => screen.getByText(text).closest('[role="cell"]') as HTMLElement;
const menuCell = () =>
  screen.getByRole("button", { name: FR_DATA_GRID_LABELS.rowActionsLabel }).closest('[role="cell"]') as HTMLElement;
const menuHeader = () => screen.getAllByRole("columnheader").at(-1) as HTMLElement;
const edge = (element: HTMLElement) => getComputedStyle(element).boxShadow;

describe("DataGrid — a pinned column over scrolled content draws its edge (KAN-940)", () => {
  it("draws the row-menu column's edge only while columns hide beneath it", () => {
    const scroller = renderGrid();

    // Everything fits: no edge on either side.
    layOut(scroller, { scrollWidth: 900, clientWidth: 900, scrollLeft: 0 });
    expect(edge(menuCell())).toBe("");
    expect(edge(cellOf("Golf"))).toBe("");

    // 1387 px of columns in 976: columns hide to the right only.
    layOut(scroller, { scrollWidth: 1387, clientWidth: 976, scrollLeft: 0 });
    expect(edge(menuCell())).not.toBe("");
    expect(edge(menuHeader())).not.toBe("");
    expect(edge(cellOf("Golf"))).toBe("");

    // Scrolled to the end: hidden to the left only.
    layOut(scroller, { scrollWidth: 1387, clientWidth: 976, scrollLeft: 411 });
    expect(edge(menuCell())).toBe("");
    expect(edge(cellOf("Golf"))).not.toBe("");

    // In between: both edges.
    layOut(scroller, { scrollWidth: 1387, clientWidth: 976, scrollLeft: 200 });
    expect(edge(menuCell())).not.toBe("");
    expect(edge(cellOf("Golf"))).not.toBe("");
  });

  it("draws the left edge on the last left-pinned column only, the selection column included", () => {
    const scroller = renderGrid({ selectable: true });
    layOut(scroller, { scrollWidth: 1387, clientWidth: 976, scrollLeft: 200 });
    expect(edge(cellOf("Golf"))).not.toBe("");
    expect(edge(cellOf("S-1"))).toBe("");
    const checkboxCell = screen.getByRole("checkbox", { name: "S-1" }).closest('[role="cell"]') as HTMLElement;
    expect(edge(checkboxCell)).toBe("");
  });
});
