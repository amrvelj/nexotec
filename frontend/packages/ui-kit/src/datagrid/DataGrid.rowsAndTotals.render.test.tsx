// @vitest-environment jsdom
import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { DataGrid, type DataGridProps } from "./DataGrid";
import type { GridColumnDef } from "./types";
import type { ColumnLayoutState } from "./columnLayout";
import { FR_DATA_GRID_LABELS } from "../test/frenchLabels";

// KAN-1204 PR 4a (ADR-377 (6), (7)): one-line rows at two heights; narrow fixed widths with the
// growing columns sharing the spare width; a list with sums has a totals row.

vi.mock("@tanstack/react-virtual", () => ({
  useVirtualizer: ({ count, estimateSize }: { count: number; estimateSize: () => number }) => {
    const size = estimateSize();
    return {
      getVirtualItems: () => Array.from({ length: count }, (_, index) => ({ index, key: index, start: index * size, size })),
      getTotalSize: () => count * size,
      measure: () => {},
      scrollToIndex: () => {},
    };
  },
}));

interface Car {
  id: string;
  name: string;
  days: number;
}

const columns: GridColumnDef<Car>[] = [
  { id: "id", header: "NUMÉRO", cell: ({ row }) => row.original.id, meta: { pinned: "left", width: 72 } },
  { id: "name", header: "VÉHICULE", cell: ({ row }) => row.original.name, meta: { width: 180, grow: true } },
  { id: "days", header: "JOURS", cell: ({ row }) => row.original.days, meta: { width: 56, align: "right" } },
];
const ROWS: Car[] = [
  { id: "L-1", name: "Golf", days: 12 },
  { id: "L-2", name: "Octavia", days: 90 },
];

function grid(props: Partial<DataGridProps<Car>> = {}) {
  return (
    <DataGrid<Car>
      columns={columns}
      rows={ROWS}
      getRowId={(r) => r.id}
      sort={[]}
      onSortChange={() => {}}
      density="default"
      loading={false}
      fetchingNextPage={false}
      hasNextPage={false}
      onLoadMore={() => {}}
      total={2}
      totalIsEstimate={false}
      isFiltered={false}
      labels={FR_DATA_GRID_LABELS}
      emptyState={{ icon: null, title: "", description: "" }}
      {...props}
    />
  );
}

const cellsOf = (row: HTMLElement) => within(row).getAllByRole("cell") as HTMLElement[];

describe("DataGrid — rows, widths and totals (KAN-1204 PR 4a)", () => {
  it("draws a stored «comfortable» at the roomy one-line height, compact lower", () => {
    const heightOf = (density: "compact" | "default" | "comfortable") => {
      const { unmount } = render(grid({ density }));
      const h = (screen.getAllByRole("row")[1] as HTMLElement).style.height;
      unmount();
      return h;
    };
    expect([heightOf("compact"), heightOf("default"), heightOf("comfortable")]).toEqual(["32px", "40px", "40px"]);
  });

  it("a drag on a growing column moves its own width, never the grown one on screen (review of 4adbc21, ADR-060)", () => {
    const layout: ColumnLayoutState = { order: ["id", "name", "days"], hidden: [], widths: {}, pinnedLeft: [] };
    const onColumnLayoutChange = vi.fn();
    render(grid({ columnLayout: layout, onColumnLayoutChange }));
    const heading = screen.getByRole("columnheader", { name: /VÉHICULE/ });
    // Grown on a wide screen: 1'268 px on screen for its own 180.
    heading.getBoundingClientRect = () => ({ width: 1268 }) as DOMRect;
    fireEvent.mouseDown(heading.querySelector(".dg-resize-handle")!, { clientX: 500 });
    fireEvent.mouseMove(window, { clientX: 510 });
    fireEvent.mouseUp(window);
    expect(onColumnLayoutChange).toHaveBeenLastCalledWith(expect.objectContaining({ widths: { name: 190 } }));
  });

  it("keeps a fixed width fixed and lets a growing column share the spare width from its own", () => {
    render(grid());
    const [id, name, days] = cellsOf(screen.getAllByRole("row")[1]);
    expect(id.style.flex).toBe("0 0 72px");
    expect(name.style.flex).toBe("1 1 180px");
    expect(days.style.flex).toBe("0 0 56px");
    const heading = screen.getByRole("columnheader", { name: /VÉHICULE/ });
    expect(heading.style.flex).toBe("1 1 180px");
  });

  it("draws the totals row under the rows, each figure in its column, named by the caller", () => {
    render(grid({ totals: { label: "Totaux", cells: { id: "2 véh.", days: "Ø 51" } } }));
    const totals = screen.getByRole("row", { name: "Totaux" });
    expect(cellsOf(totals).map((c) => c.textContent)).toEqual(["2 véh.", "", "Ø 51"]);
    expect(totals.closest("[data-dg-totals]")).not.toBeNull();
    // The figures line up under their columns: the same widths as the rows'.
    expect(cellsOf(totals).map((c) => c.style.flex)).toEqual(["0 0 72px", "1 1 180px", "0 0 56px"]);
  });

  it("draws the totals row's selection cell in the row's own colour", () => {
    render(
      grid({
        totals: { label: "Totaux", cells: {} },
        selection: { selectedIds: new Set(), onSelectionChange: () => {}, selectAllLabel: "Tout", selectRowLabel: () => "Ligne" },
      }),
    );
    const [select] = cellsOf(screen.getByRole("row", { name: "Totaux" }));
    expect(select.style.backgroundColor).not.toBe("rgb(255, 255, 255)");
    expect(select.style.backgroundColor).not.toBe("");
  });

  it("draws no totals row on a list without sums, nor while loading or empty", () => {
    const { rerender } = render(grid());
    expect(document.querySelector("[data-dg-totals]")).toBeNull();
    rerender(grid({ totals: { label: "Totaux", cells: {} }, loading: true }));
    expect(document.querySelector("[data-dg-totals]")).toBeNull();
    rerender(grid({ totals: { label: "Totaux", cells: {} }, rows: [] }));
    expect(document.querySelector("[data-dg-totals]")).toBeNull();
  });
});
