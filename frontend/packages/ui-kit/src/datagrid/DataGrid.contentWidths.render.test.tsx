// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { MantineProvider } from "@mantine/core";
import { DataGrid } from "./DataGrid";
import type { GridColumnDef } from "./types";
import { FR_DATA_GRID_LABELS } from "../test/frenchLabels";
import { resolvedLength } from "../test/resolvedLength";
import { testTheme } from "../test/testTheme";

vi.mock("@tanstack/react-virtual", () => ({
  useVirtualizer: ({ count, estimateSize }: { count: number; estimateSize: () => number }) => {
    const size = estimateSize();
    return {
      getVirtualItems: () => Array.from({ length: count }, (_, index) => ({ index, key: index, start: index * size, size })),
      getTotalSize: () => count * size,
      measure: () => {},
    };
  },
}));

// KAN-946 — columns without a width of their own shared the grid's width equally, whatever they held: a site's
// name was cut beside a code of two letters. Each now starts from the width its content needs and only the spare
// width is shared. jsdom lays nothing out, so a cell needs ten pixels a character here, plus its padding of 28.
// What a browser makes of it: `e2e-layout/gridContentWidths.layout.ts`.

const PADDING = 28;
beforeEach(() => {
  vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(function (this: HTMLElement) {
    // The content's own width is there only while the grid measures; else the cell's.
    const measuring = this.dataset.dgFit !== undefined && this.closest("[data-dg-measuring]") !== null;
    return { width: measuring ? (this.textContent ?? "").length * 10 + PADDING : 0 } as DOMRect;
  });
});
afterEach(() => vi.restoreAllMocks());

interface Site {
  id: string;
  name: string;
  code: string;
  address: string;
}
const SITE: Site = { id: "1", name: "Hauptsitz Zürich", code: "ZH", address: "Technikumstrasse 3, 8400 Winterthur" };
const columns: GridColumnDef<Site>[] = [
  { id: "name", header: "NAME", cell: ({ row }) => row.original.name },
  { id: "code", header: "CODE", cell: ({ row }) => row.original.code },
  { id: "address", header: "ADRESSE", cell: ({ row }) => row.original.address },
  { id: "fixed", header: "FIXE", cell: () => "a fixed column's long text", meta: { width: 90 } },
];

const grid = (rows: Site[]) => (
  <MantineProvider theme={testTheme}>
    <DataGrid<Site>
      columns={columns}
      rows={rows}
      getRowId={(r) => r.id}
      sort={[]}
      onSortChange={() => {}}
      density="default"
      loading={false}
      fetchingNextPage={false}
      hasNextPage={false}
      onLoadMore={() => {}}
      total={rows.length}
      totalIsEstimate={false}
      isFiltered={false}
      labels={FR_DATA_GRID_LABELS}
      emptyState={{ icon: null, title: "", description: "" }}
    />
  </MantineProvider>
);
const cell = (text: string) => screen.getByText(text).closest('[role="cell"]') as HTMLElement;
const heading = (name: string) => screen.getByRole("columnheader", { name });

describe("DataGrid: a column without a width starts from its content (KAN-946)", () => {
  it("is at least as wide as its widest value, heading and cells alike", () => {
    render(grid([SITE]));
    expect(resolvedLength(cell("Hauptsitz Zürich"), "minWidth")).toBe("188px");
    expect(resolvedLength(heading("NAME"), "minWidth")).toBe("188px");
    // A short value keeps the 120 px floor.
    expect(resolvedLength(cell("ZH"), "minWidth")).toBe("120px");
  });

  it("holds open at most 240 px for a long value, and knows what it needs for the spare width", () => {
    render(grid([SITE]));
    expect(resolvedLength(cell(SITE.address), "minWidth")).toBe("240px");
    // jsdom drops a `flex` with a `var()` in it: the browser lane sees what the columns make of these.
    const table = screen.getByRole("table");
    expect(table.style.getPropertyValue("--dg-col-fit-address")).toBe("378px");
    expect(table.style.getPropertyValue("--dg-col-fit-code")).toBe("48px");
    expect(table.style.getPropertyValue("--dg-col-fit-fixed")).toBe("");
  });

  it("leaves a column with a width alone", () => {
    render(grid([SITE]));
    expect(cell("a fixed column's long text").style.minWidth).toBe("90px");
  });

  it("grows with the next page's longer value and never shrinks back under the reader", () => {
    const { rerender } = render(grid([SITE]));
    rerender(grid([SITE, { ...SITE, id: "2", name: "Karosseriezentrum" }]));
    expect(resolvedLength(cell("Karosseriezentrum"), "minWidth")).toBe("198px");
    rerender(grid([{ ...SITE, id: "3", name: "Bern" }]));
    expect(resolvedLength(cell("Bern"), "minWidth")).toBe("198px");
  });

  it("leaves no trace of the measuring", () => {
    render(grid([SITE]));
    expect(document.querySelector("[data-dg-measuring]")).toBeNull();
  });
});
