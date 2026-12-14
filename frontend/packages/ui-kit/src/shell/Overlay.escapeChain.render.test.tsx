// @vitest-environment jsdom
import { describe, expect, it, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MantineProvider } from "@mantine/core";
import { useEffect, useState, type ReactNode } from "react";
import { testTheme } from "../test/testTheme";
import { FR_ACTION_BAR_LABELS, FR_DATA_GRID_LABELS, FR_VIEWS_AND_FILTERS_LABELS } from "../test/frenchLabels";
import { ActionBar } from "../datagrid/ActionBar";
import { DataGrid } from "../datagrid/DataGrid";
import { ViewsAndFilters } from "../datagrid/ViewsAndFilters";
import type { GridColumnDef } from "../datagrid/types";
import { OverlayProvider, useOverlay } from "./Overlay";

// jsdom has no layout: render every row.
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

// KAN-1101 — UI/UX Specification § Keyboard: Esc runs clear search → clear selection → close
// panel → close dialog, checked end to end on a grid screen inside an Overlay layer (the
// configurator's catalogue browse is one). Before the fix, the selection step held only while
// focus was in the search box or on a row: with focus on one of the Action Bar's own buttons
// (density, refresh, a panel's trigger once the panel had closed) or on the grid's
// «select all» header, the next Esc closed the layer with the selection still standing.

interface Row {
  id: string;
  name: string;
}
const ROWS: Row[] = [
  { id: "a", name: "Alfa" },
  { id: "b", name: "Bravo" },
];
const columns: GridColumnDef<Row>[] = [{ id: "name", header: "Nom", cell: ({ row }) => row.original.name }];

function GridScreen() {
  const [search, setSearch] = useState("golf");
  const [selected, setSelected] = useState<Set<string>>(new Set(["a", "b"]));
  return (
    <div>
      <ActionBar
        searchValue={search}
        onSearchChange={setSearch}
        searchPlaceholder="Rechercher…"
        density="default"
        onDensityChange={() => {}}
        onRefresh={() => {}}
        filterSlot={
          <ViewsAndFilters
            currentViewName="Tous les véhicules"
            views={[]}
            onApplyView={() => {}}
            onSaveCurrentAsView={() => {}}
            onDeleteView={() => {}}
            onSetDefaultView={() => {}}
            fields={[{ id: "canton", label: "Canton", type: "text" }]}
            predicates={[]}
            onPredicatesChange={() => {}}
            onResetFilters={() => {}}
            labels={FR_VIEWS_AND_FILTERS_LABELS}
          />
        }
        selection={{ count: selected.size, onClear: () => setSelected(new Set()) }}
        labels={FR_ACTION_BAR_LABELS}
      />
      <DataGrid<Row>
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
        selection={{
          selectedIds: selected,
          onSelectionChange: setSelected,
          selectAllLabel: "Tout choisir",
          selectRowLabel: (r) => `Choisir ${r.name}`,
        }}
      />
      <output data-testid="selected">{selected.size}</output>
    </div>
  );
}

function OpensOnMount({ content, onClose }: { content: ReactNode; onClose: () => void }) {
  const overlay = useOverlay();
  useEffect(() => {
    overlay.push({ key: "layer", content, onClose });
    // Push once, on mount.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  return null;
}

async function mount() {
  const onClose = vi.fn();
  render(
    <MantineProvider theme={testTheme}>
      <OverlayProvider closeLabel="Fermer">
        <OpensOnMount content={<GridScreen />} onClose={onClose} />
      </OverlayProvider>
    </MantineProvider>,
  );
  await screen.findByRole("button", { name: "Fermer" });
  return onClose;
}

const layerOpen = () => screen.queryByRole("button", { name: "Fermer" }) !== null;
const selectedCount = () => screen.getByTestId("selected").textContent;
const panelOpen = () => screen.queryByText(FR_VIEWS_AND_FILTERS_LABELS.viewsHeading) !== null;

describe("§ Keyboard's Esc chain, end to end inside an Overlay (KAN-1101)", () => {
  it("search, then selection, then the open panel, then the layer: one step per Esc", async () => {
    const user = userEvent.setup();
    const onClose = await mount();
    const search = screen.getByPlaceholderText("Rechercher…");
    search.focus();

    await user.keyboard("{Escape}");
    expect(search).toHaveValue("");
    expect(selectedCount()).toBe("2");

    await user.keyboard("{Escape}");
    expect(selectedCount()).toBe("0");
    expect(layerOpen()).toBe(true);

    const trigger = screen.getByRole("button", { name: /Tous les véhicules/ });
    await user.click(trigger);
    await screen.findByText(FR_VIEWS_AND_FILTERS_LABELS.viewsHeading);
    await user.keyboard("{Escape}");
    await waitFor(() => expect(panelOpen()).toBe(false));
    expect(layerOpen()).toBe(true);
    expect(onClose).not.toHaveBeenCalled();

    await user.keyboard("{Escape}");
    expect(layerOpen()).toBe(false);
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("an open panel over a selection: Esc closes the panel, the next clears the selection, the third the layer", async () => {
    const user = userEvent.setup();
    const onClose = await mount();
    const trigger = screen.getByRole("button", { name: /Tous les véhicules/ });
    await user.click(trigger);
    await screen.findByText(FR_VIEWS_AND_FILTERS_LABELS.viewsHeading);
    trigger.focus();

    await user.keyboard("{Escape}");
    await waitFor(() => expect(panelOpen()).toBe(false));
    expect(selectedCount()).toBe("2");
    expect(layerOpen()).toBe(true);

    trigger.focus();
    await user.keyboard("{Escape}");
    expect(selectedCount()).toBe("0");
    expect(layerOpen()).toBe(true);

    await user.keyboard("{Escape}");
    expect(layerOpen()).toBe(false);
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  // The density and refresh buttons name themselves in a tooltip on focus (KAN-420): the first
  // Esc dismisses that tooltip, the innermost open thing (WCAG 1.4.13), and nothing else.
  for (const [where, focus, tooltip] of [
    ["the density button", () => screen.getByRole("button", { name: FR_ACTION_BAR_LABELS.densityAriaLabel }).focus(), true],
    ["the refresh button", () => screen.getByRole("button", { name: FR_ACTION_BAR_LABELS.refresh }).focus(), true],
    ["the grid's «select all» checkbox", () => screen.getByRole("checkbox", { name: "Tout choisir" }).focus(), false],
  ] as const) {
    it(`focus on ${where}: Esc clears the selection before it closes the layer`, async () => {
      const user = userEvent.setup();
      const onClose = await mount();
      focus();

      if (tooltip) {
        expect(await screen.findByRole("tooltip")).toBeInTheDocument();
        await user.keyboard("{Escape}");
        await waitFor(() => expect(screen.queryByRole("tooltip")).toBeNull());
        expect(selectedCount()).toBe("2");
        expect(layerOpen()).toBe(true);
      }

      await user.keyboard("{Escape}");
      expect(selectedCount()).toBe("0");
      expect(layerOpen()).toBe(true);
      expect(onClose).not.toHaveBeenCalled();

      await user.keyboard("{Escape}");
      expect(layerOpen()).toBe(false);
      expect(onClose).toHaveBeenCalledTimes(1);
    });
  }
});
