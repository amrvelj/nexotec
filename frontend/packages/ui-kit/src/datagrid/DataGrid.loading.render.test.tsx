// @vitest-environment jsdom
import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { MantineProvider } from "@mantine/core";
import { testTheme } from "../test/testTheme";
import { DataGrid } from "./DataGrid";
import type { GridColumnDef } from "./types";
import { FR_DATA_GRID_LABELS } from "../test/frenchLabels";

// jsdom has no layout: the virtualizer is replaced as in the other render tests.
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

// KAN-917 — while the first page loads, the grid shows that it loads: the
// skeleton rows stand in a rowgroup as tall as they are (at the virtualizer's
// 0 px they hung in an empty band, read as a blank grid) and the footer says
// it is loading instead of «0 shown».

interface Row {
  id: string;
}

const columns: GridColumnDef<Row>[] = [{ id: "id", header: "CODE", cell: ({ row }) => row.original.id }];

function renderGrid(loading: boolean, fetchingNextPage = false, rows: Row[] = []) {
  render(
    <MantineProvider theme={testTheme}>
      <DataGrid<Row>
        columns={columns}
        rows={rows}
        getRowId={(r) => r.id}
        sort={[]}
        onSortChange={() => {}}
        density="default"
        loading={loading}
        fetchingNextPage={fetchingNextPage}
        hasNextPage={fetchingNextPage}
        onLoadMore={() => {}}
        total={null}
        totalIsEstimate={false}
        isFiltered={false}
        labels={FR_DATA_GRID_LABELS}
        emptyState={{ icon: null, title: "Rien", description: "" }}
      />
    </MantineProvider>,
  );
}

describe("DataGrid while the first page loads (KAN-917)", () => {
  it("shows skeleton rows in a rowgroup as tall as they are, and says it is loading", () => {
    renderGrid(true);
    const skeletons = screen.getAllByTestId("datagrid-skeleton-row");
    expect(skeletons).toHaveLength(8);
    const rowgroup = skeletons[0].parentElement as HTMLElement;
    expect(rowgroup.getAttribute("aria-busy")).toBe("true");
    expect(parseFloat(rowgroup.style.height)).toBeGreaterThan(0);
    expect(screen.getByText(FR_DATA_GRID_LABELS.loadingMore)).toBeTruthy();
    expect(screen.queryByText(FR_DATA_GRID_LABELS.showing(0))).toBeNull();
    expect(screen.queryByText("Rien")).toBeNull();
  });

  it("shows the count and the empty state once loaded", () => {
    renderGrid(false);
    expect(screen.queryAllByTestId("datagrid-skeleton-row")).toHaveLength(0);
    expect(screen.getByText(FR_DATA_GRID_LABELS.showing(0))).toBeTruthy();
    expect(screen.getByText("Rien")).toBeTruthy();
  });

  it("KAN-1213: is marked busy while it fetches the next page, and not once it has", () => {
    renderGrid(false, true, [{ id: "A-1" }]);
    const skeletons = screen.getAllByTestId("datagrid-skeleton-row");
    expect(skeletons).toHaveLength(3);
    expect((skeletons[0].parentElement as HTMLElement).getAttribute("aria-busy")).toBe("true");
  });

  it("KAN-1213: a loaded grid is not marked busy", () => {
    renderGrid(false, false, [{ id: "A-1" }]);
    const rowgroup = screen.getByText("A-1").closest('[role="rowgroup"]') as HTMLElement;
    expect(rowgroup.hasAttribute("aria-busy")).toBe(false);
  });
});
