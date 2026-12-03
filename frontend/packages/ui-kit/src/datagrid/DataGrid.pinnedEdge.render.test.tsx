// @vitest-environment jsdom
import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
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

// KAN-924 — at 1135 px the stock grid's columns overflow sideways and the
// pinned row-menu column cut «48'500 km» to «48'5…» with no edge, so the cut
// read as the value. The scroll container now says which sides hide columns;
// a pinned column then draws its edge and fades what passes beneath it
// (datagrid.css). jsdom lays nothing out, so the widths are set by hand.

interface Row {
  id: string;
  km: string;
}
const columns: GridColumnDef<Row>[] = [
  { id: "id", header: "NUMÉRO", cell: ({ row }) => row.original.id, meta: { pinned: "left" } },
  { id: "km", header: "KILOMÉTRAGE", cell: ({ row }) => row.original.km, meta: { align: "right" } },
];

function renderGrid() {
  render(
    <MantineProvider theme={testTheme}>
      <DataGrid<Row>
        columns={columns}
        rows={[{ id: "S-1", km: "48'500 km" }]}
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

describe("DataGrid — a pinned column over scrolled content shows its edge (KAN-924)", () => {
  it("marks the hidden sides as the grid scrolls, and the pinned cells it applies to", () => {
    const scroller = renderGrid();
    const menuCell = screen.getByRole("button", { name: FR_DATA_GRID_LABELS.rowActionsLabel }).closest('[role="cell"]') as HTMLElement;
    const idCell = screen.getByText("S-1").closest('[role="cell"]') as HTMLElement;
    expect(menuCell.dataset.pinned).toBe("right");
    expect(idCell.dataset.pinned).toBe("left");

    // Everything fits: no edge on either side.
    layOut(scroller, { scrollWidth: 900, clientWidth: 900, scrollLeft: 0 });
    expect(scroller.dataset.hiddenRight).toBeUndefined();
    expect(scroller.dataset.hiddenLeft).toBeUndefined();

    // 1387 px of columns in 976: columns hide to the right only.
    layOut(scroller, { scrollWidth: 1387, clientWidth: 976, scrollLeft: 0 });
    expect(scroller.dataset.hiddenRight).toBe("true");
    expect(scroller.dataset.hiddenLeft).toBeUndefined();

    // Scrolled to the end: hidden to the left only.
    layOut(scroller, { scrollWidth: 1387, clientWidth: 976, scrollLeft: 411 });
    expect(scroller.dataset.hiddenRight).toBeUndefined();
    expect(scroller.dataset.hiddenLeft).toBe("true");
  });
});
