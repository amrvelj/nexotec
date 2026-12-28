// @vitest-environment jsdom
import { useState } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MantineProvider } from "@mantine/core";
import { DataGrid, type DataGridProps } from "./DataGrid";
import { ColumnChooser } from "./ColumnChooser";
import { defaultColumnLayout, registryFromColumns, type ColumnLayoutState } from "./columnLayout";
import type { GridColumnDef } from "./types";
import { FR_DATA_GRID_LABELS, FR_GRID_TOOLBAR_LABELS } from "../test/frenchLabels";
import { testTheme } from "../test/testTheme";

// KAN-1204 PR 4b (ADR-377 (6)): columns marked `auto` appear by themselves as the grid's width
// allows, by rank; the user's own on/off lies on top and «Wieder automatisch» drops it; the footer
// names the sort when the list gives the words.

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

// jsdom lays nothing out: the grid's width is set here, and the observer answers at once.
let gridWidth = 0;
beforeEach(() => {
  vi.stubGlobal(
    "ResizeObserver",
    class {
      private readonly cb: () => void;
      constructor(cb: () => void) {
        this.cb = cb;
      }
      observe() {
        this.cb();
      }
      disconnect() {}
      unobserve() {}
    },
  );
  Object.defineProperty(HTMLElement.prototype, "clientWidth", { configurable: true, get: () => gridWidth });
});
afterEach(() => {
  vi.unstubAllGlobals();
  delete (HTMLElement.prototype as { clientWidth?: number }).clientWidth;
});

interface Car {
  id: string;
}
const col = (id: string, meta: GridColumnDef<Car>["meta"]): GridColumnDef<Car> => ({ id, header: id.toUpperCase(), cell: () => id, meta });
const columns: GridColumnDef<Car>[] = [
  col("nr", { width: 80, pinned: "left", locked: true }),
  col("name", { width: 200, grow: true }),
  col("colour", { width: 100, auto: 2 }),
  col("gear", { width: 70, auto: 3 }),
  col("km", { width: 90, auto: 1 }),
  col("seller", { width: 120, defaultVisible: false }),
];
const registry = registryFromColumns(columns);

function grid(props: Partial<DataGridProps<Car>> = {}) {
  return (
    <DataGrid<Car>
      columns={columns}
      rows={[{ id: "a" }]}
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
      {...props}
    />
  );
}

const headings = () => screen.getAllByRole("columnheader").map((h) => h.textContent?.replace(/[^A-Z]/g, ""));

describe("DataGrid — automatic columns (KAN-1204 PR 4b)", () => {
  it("draws the automatic columns by rank while they fit; the frozen and fixed ones always", () => {
    gridWidth = 1000;
    const { unmount } = render(grid({ columnLayout: defaultColumnLayout(registry), onColumnLayoutChange: () => {} }));
    expect(headings()).toEqual(["NR", "NAME", "COLOUR", "GEAR", "KM"]);
    unmount();
    // 280 for nr and name, km (rank 1) 90, colour (rank 2) 100: gear (rank 3) no longer fits.
    gridWidth = 500;
    render(grid({ columnLayout: defaultColumnLayout(registry), onColumnLayoutChange: () => {} }));
    expect(headings()).toEqual(["NR", "NAME", "COLOUR", "KM"]);
  });

  it("the user's own choice lies on top: a column switched off stays off, one switched on is always drawn", () => {
    gridWidth = 1000;
    const layout: ColumnLayoutState = { ...defaultColumnLayout(registry), hidden: ["colour"] };
    render(grid({ columnLayout: layout, onColumnLayoutChange: () => {} }));
    expect(headings()).toEqual(["NR", "NAME", "GEAR", "KM", "SELLER"]);
  });

  it("a column switched on is drawn under width pressure; the automatic ones make room by rank", () => {
    // nr 80 + name 200 + seller 120 = 400 always; km (rank 1) 90 fits in 500, colour does not.
    gridWidth = 500;
    render(grid({ columnLayout: { ...defaultColumnLayout(registry), hidden: [] }, onColumnLayoutChange: () => {} }));
    expect(headings()).toEqual(["NR", "NAME", "KM", "SELLER"]);
  });

  it("an automatic column the user switched on is drawn whatever the width (Anto, 22.12.2026)", () => {
    // 280 for nr and name; at 400 km (rank 1) fits, colour (rank 2) does not …
    gridWidth = 400;
    const { unmount } = render(grid({ columnLayout: defaultColumnLayout(registry), onColumnLayoutChange: () => {} }));
    expect(headings()).toEqual(["NR", "NAME", "KM"]);
    unmount();
    // … pinned on, colour is drawn and the automatic ones make room by rank around it.
    render(grid({ columnLayout: { ...defaultColumnLayout(registry), shown: ["colour"] }, onColumnLayoutChange: () => {} }));
    expect(headings()).toEqual(["NR", "NAME", "COLOUR"]);
  });

  it("an unsized column weighs what its `fitChars` keeps free, so no later column crowds it out of sight (KAN-1651)", () => {
    // nr 80 and an unsized name of 40 characters: 40 × 14 px × 0.62 em + 28 px of padding = 376. km (90) fits
    // from 546 px on (the grid measures in steps of 20), not from 290 as at the bare 120 px.
    const wide = [columns[0], col("name", { fitChars: 40 }), columns[4]];
    const layout = defaultColumnLayout(registryFromColumns(wide));
    gridWidth = 540;
    const { unmount } = render(grid({ columns: wide, columnLayout: layout, onColumnLayoutChange: () => {} }));
    expect(headings()).toEqual(["NR", "NAME"]);
    unmount();
    gridWidth = 560;
    render(grid({ columns: wide, columnLayout: layout, onColumnLayoutChange: () => {} }));
    expect(headings()).toEqual(["NR", "NAME", "KM"]);
  });

  it("draws every column while the width is unknown, and on a grid without a column layout (ADR-092, ADR-060)", () => {
    gridWidth = 0;
    const { unmount } = render(grid({ columnLayout: defaultColumnLayout(registry), onColumnLayoutChange: () => {} }));
    expect(headings()).toEqual(["NR", "NAME", "COLOUR", "GEAR", "KM"]);
    unmount();
    gridWidth = 300;
    render(grid());
    expect(headings()).toEqual(["NR", "NAME", "COLOUR", "GEAR", "KM", "SELLER"]);
  });

  it("names the first sort in the footer when the list gives the words", () => {
    gridWidth = 0;
    render(grid({ sort: [{ field: "km", direction: "desc" }], labels: { ...FR_DATA_GRID_LABELS, sortedBy: (c, d) => `trié par ${c} ${d === "asc" ? "▲" : "▼"}` } }));
    expect(screen.getByText(/trié par KM ▼/)).toBeTruthy();
  });
});

describe("ColumnChooser — the automatic columns' line (KAN-1204 PR 4b)", () => {
  function Chooser() {
    const [layout, setLayout] = useState(defaultColumnLayout(registry));
    return <ColumnChooser registry={registry} layout={layout} onLayoutChange={setLayout} labels={FR_GRID_TOOLBAR_LABELS.columnChooser} />;
  }

  it("says the columns are automatic; once one is switched, says so and offers «Wieder automatisch», which drops the choice", async () => {
    const user = userEvent.setup();
    render(
      <MantineProvider theme={testTheme}>
        <Chooser />
      </MantineProvider>,
    );
    expect(screen.getByText("Automatique : autant de colonnes que l’écran en contient.")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Revenir à l’automatique" })).toBeNull();
    await user.click(screen.getByRole("checkbox", { name: /COLOUR/ }));
    expect(screen.getByText(/Choix personnel/)).toBeTruthy();
    // Switched on again, it is pinned on: still the user's own choice.
    await user.click(screen.getByRole("checkbox", { name: /COLOUR/ }));
    expect((screen.getByRole("checkbox", { name: /COLOUR/ }) as HTMLInputElement).checked).toBe(true);
    expect(screen.getByText(/Choix personnel/)).toBeTruthy();
    await user.click(screen.getByRole("button", { name: "Revenir à l’automatique" }));
    expect(screen.getByText("Automatique : autant de colonnes que l’écran en contient.")).toBeTruthy();
    expect((screen.getByRole("checkbox", { name: /COLOUR/ }) as HTMLInputElement).checked).toBe(true);
  });
});

describe("«Ansicht» — an automatic column the width leaves out (Anto, 22.12.2026, KAN-1305)", () => {
  function GridWithChooser() {
    const [layout, setLayout] = useState(defaultColumnLayout(registry));
    return grid({
      columnLayout: layout,
      onColumnLayoutChange: setLayout,
      toolbar: <ColumnChooser registry={registry} layout={layout} onLayoutChange={setLayout} labels={FR_GRID_TOOLBAR_LABELS.columnChooser} />,
    });
  }
  const box = (name: RegExp) => screen.getByRole("checkbox", { name }) as HTMLInputElement;

  it("shows it unticked with «ne tient pas»; one tick pins it on, and the one now left out says so", async () => {
    const user = userEvent.setup();
    // 280 for nr and name; at 400 km (rank 1) fits, colour (rank 2) and gear (rank 3) do not.
    gridWidth = 400;
    render(
      <MantineProvider theme={testTheme}>
        <GridWithChooser />
      </MantineProvider>,
    );
    expect(headings()).toEqual(["NR", "NAME", "KM"]);
    expect(box(/^COLOUR/).checked).toBe(false);
    expect(box(/^COLOUR/).closest("label")?.textContent).toContain("ne tient pas");
    expect(box(/^KM/).checked).toBe(true);
    expect(box(/^KM/).closest("label")?.textContent).not.toContain("ne tient pas");
    await user.click(box(/^COLOUR/));
    expect(headings()).toEqual(["NR", "NAME", "COLOUR"]);
    expect(box(/^COLOUR/).checked).toBe(true);
    expect(box(/^COLOUR/).closest("label")?.textContent).not.toContain("ne tient pas");
    expect(box(/^KM/).checked).toBe(false);
    expect(box(/^KM/).closest("label")?.textContent).toContain("ne tient pas");
    expect(screen.getByText(/Choix personnel/)).toBeTruthy();
  });
});
