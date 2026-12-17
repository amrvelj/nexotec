// @vitest-environment jsdom
import { createElement, Profiler, type ComponentProps } from "react";
import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { DataGrid } from "./DataGrid";
import type { ColumnLayoutState } from "./columnLayout";
import type { GridColumnDef, SortSpec } from "./types";
import { FR_DATA_GRID_LABELS } from "../test/frenchLabels";

// jsdom has no layout (see DataGrid.rowActivate.render.test.tsx): render
// every row instead of letting TanStack Virtual window down to none.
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

// KAN-1158 — a column toggle re-rendered every header: each got new
// callbacks on every grid render (its heading measurement, its resize, the
// caller's inline `onSortChange`). Header cells are memoised now, and what
// they call back through is stable. An unsorted sortable header draws one
// `ChevronsUpDown` per render, so counting that icon's renders counts header
// renders; the grid's commits are counted by a React `<Profiler>`.
const iconRenders = vi.hoisted(() => ({ count: 0 }));
vi.mock("lucide-react", async (importOriginal) => {
  const lucide = await importOriginal<typeof import("lucide-react")>();
  return {
    ...lucide,
    ChevronsUpDown: (props: ComponentProps<typeof lucide.ChevronsUpDown>) => {
      iconRenders.count += 1;
      return createElement(lucide.ChevronsUpDown, props);
    },
  };
});

interface Row {
  id: string;
  name: string;
  city: string;
  phone: string;
}

const columns: GridColumnDef<Row>[] = [
  { id: "id", header: "NUMÉRO", cell: ({ row }) => row.original.id, meta: { pinned: "left" } },
  { id: "name", header: "NOM", cell: ({ row }) => row.original.name },
  { id: "city", header: "LOCALITÉ", cell: ({ row }) => row.original.city },
  { id: "phone", header: "MOBILE", cell: ({ row }) => row.original.phone },
];
// Stable, as a caller's query data is: new rows make TanStack Table reset its
// paging state, a commit of its own that is no part of a toggle.
const ROWS: Row[] = [
  { id: "K-1", name: "Müller Hans", city: "Bern", phone: "079 000 00 01" },
  { id: "K-2", name: "Rossi Anna", city: "Lugano", phone: "079 000 00 02" },
];
const SORTABLE = new Set(["id", "name", "city", "phone"]);
const SORT: SortSpec[] = [];
const layout = (hidden: string[]): ColumnLayoutState => ({ order: ["id", "name", "city", "phone"], hidden, widths: {}, pinnedLeft: [] });

function grid(columnLayout: ColumnLayoutState, onSortChange: (sort: SortSpec[]) => void, onCommit: () => void) {
  return (
    <Profiler id="grid" onRender={onCommit}>
      <DataGrid<Row>
        columns={columns}
        rows={ROWS}
        getRowId={(r) => r.id}
        sort={SORT}
        // A new closure on every render, as callers write it.
        onSortChange={(next) => onSortChange(next)}
        sortableFields={SORTABLE}
        density="default"
        loading={false}
        fetchingNextPage={false}
        hasNextPage={false}
        onLoadMore={() => {}}
        total={2}
        totalIsEstimate={false}
        isFiltered={false}
        columnLayout={columnLayout}
        onColumnLayoutChange={() => {}}
        labels={FR_DATA_GRID_LABELS}
        emptyState={{ icon: null, title: "", description: "" }}
      />
    </Profiler>
  );
}

describe("DataGrid — a column toggle renders only what changed (KAN-1158)", () => {
  it("showing a column makes one commit and renders only that column's header; hiding it renders none", () => {
    let commits = 0;
    const onCommit = () => {
      commits += 1;
    };
    const { rerender } = render(grid(layout(["phone"]), () => {}, onCommit));
    expect(iconRenders.count).toBe(3);
    // The first update after mounting also commits a render of the grid that
    // bails out (its mount measurement of the hidden sides, useHiddenSides),
    // toggle or not, before and after KAN-1158 alike: settled first.
    rerender(grid(layout(["phone"]), () => {}, onCommit));

    commits = 0;
    iconRenders.count = 0;
    rerender(grid(layout([]), () => {}, onCommit));
    expect(screen.getByRole("columnheader", { name: "MOBILE" })).toBeTruthy();
    expect(commits).toBe(1);
    expect(iconRenders.count).toBe(1);

    commits = 0;
    iconRenders.count = 0;
    rerender(grid(layout(["phone"]), () => {}, onCommit));
    expect(screen.queryByRole("columnheader", { name: "MOBILE" })).toBeNull();
    expect(commits).toBe(1);
    expect(iconRenders.count).toBe(0);
  });

  it("a header that did not re-render still sorts through the caller's latest onSortChange", () => {
    const first = vi.fn();
    const latest = vi.fn();
    const { rerender } = render(grid(layout(["phone"]), first, () => {}));
    rerender(grid(layout([]), latest, () => {}));
    fireEvent.click(screen.getByRole("columnheader", { name: "NOM" }));
    expect(first).not.toHaveBeenCalled();
    expect(latest).toHaveBeenCalledWith([{ field: "name", direction: "asc" }]);
  });
});
