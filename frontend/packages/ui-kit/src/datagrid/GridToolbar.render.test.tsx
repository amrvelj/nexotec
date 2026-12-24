// @vitest-environment jsdom
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MantineProvider } from "@mantine/core";
import { GridToolbar, type GridToolbarProps, type GridToolbarView } from "./GridToolbar";
import { DataGrid } from "./DataGrid";
import { defaultColumnLayout, type ColumnLayoutState } from "./columnLayout";
import type { Density } from "./types";
import { FR_DATA_GRID_LABELS, FR_GRID_TOOLBAR_LABELS } from "../test/frenchLabels";
import { testTheme } from "../test/testTheme";

// KAN-1204 (UIR-01 PR 2; ADR-377 (1)): the toolbar line of a list — the views as text tabs with
// their counts, the search, «Filter» with its count, «Ansicht» (the page's switches, the row
// height, the columns), then export and refresh at the right end; drawn first on the grid's card.

const VIEWS: GridToolbarView[] = [
  { id: "all", label: "Tout le stock", count: 12482 },
  { id: "pipeline", label: "Pipeline", count: 10000, countIsEstimate: true },
  { id: "mine", label: "Mes voitures" },
];

const REGISTRY = [
  { id: "number", label: "Numéro", defaultVisible: true, locked: true },
  { id: "make", label: "Marque", defaultVisible: true },
  { id: "colour", label: "Couleur", defaultVisible: false },
];

type Overrides = Partial<GridToolbarProps> & { initialDensity?: Density; onLayout?: (layout: ColumnLayoutState) => void };

function Toolbar({ initialDensity, onLayout, ...overrides }: Overrides) {
  const [search, setSearch] = useState("");
  const [density, setDensity] = useState<Density>(initialDensity ?? "default");
  const [layout, setLayout] = useState(defaultColumnLayout(REGISTRY));
  return (
    <>
      <GridToolbar
        views={VIEWS}
        activeViewId="all"
        onSelectView={() => {}}
        search={{ value: search, onChange: setSearch, placeholder: "Rechercher dans le stock…" }}
        density={density}
        onDensityChange={setDensity}
        columns={{
          registry: REGISTRY,
          layout,
          onLayoutChange: (next) => {
            setLayout(next);
            onLayout?.(next);
          },
        }}
        onRefresh={() => {}}
        labels={FR_GRID_TOOLBAR_LABELS}
        {...overrides}
      />
      <output data-testid="density">{density}</output>
    </>
  );
}

function renderToolbar(overrides: Overrides = {}) {
  return render(
    <MantineProvider theme={testTheme}>
      <Toolbar {...overrides} />
    </MantineProvider>,
  );
}

const follows = (a: Element, b: Element) => Boolean(a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING);

describe("GridToolbar — one line, in the order ADR-377 (1) gives (KAN-1204)", () => {
  it("runs tabs, search, «Filter», «Ansicht», export, refresh", () => {
    renderToolbar({
      filter: { count: 0, panel: <div /> },
      exportSlot: <button type="button">Exporter</button>,
    });
    const inOrder = [
      screen.getByRole("button", { name: "Mes voitures" }),
      screen.getByRole("textbox", { name: "Rechercher dans le stock…" }),
      screen.getByRole("button", { name: "Filtre" }),
      screen.getByRole("button", { name: "Affichage" }),
      screen.getByRole("button", { name: "Exporter" }),
      screen.getByRole("button", { name: "Actualiser" }),
    ];
    for (let i = 1; i < inOrder.length; i += 1) expect(follows(inOrder[i - 1], inOrder[i])).toBe(true);
  });

  it("draws no search box on a grid whose endpoint does not search (KAN-1207)", () => {
    renderToolbar({ search: undefined });
    expect(screen.queryByRole("textbox")).toBeNull();
    expect(screen.getByRole("button", { name: FR_GRID_TOOLBAR_LABELS.view })).toBeInTheDocument();
  });

  it("draws no «Filter» on a grid without filters", () => {
    renderToolbar();
    expect(screen.queryByRole("button", { name: /^Filtre/ })).not.toBeInTheDocument();
  });
});

describe("GridToolbar — the search and the controls after it wrap as one cluster", () => {
  it("keeps the search, «Filter», «Ansicht», export and refresh in one box at the right end", () => {
    renderToolbar({ filter: { count: 0, panel: <div /> }, exportSlot: <button type="button">Exporter</button> });
    const cluster = screen.getByRole("textbox", { name: "Rechercher dans le stock…" }).closest("label")!.parentElement!;
    for (const name of ["Filtre", "Affichage", "Exporter", "Actualiser"]) {
      expect(cluster).toContainElement(screen.getByRole("button", { name }));
    }
    expect(cluster).not.toContainElement(screen.getByRole("group", { name: "Vues" }));
    expect(cluster.style.marginLeft).toBe("auto");
  });

  it("rings the whole search box while the field has the focus, not the bare field inside it", async () => {
    renderToolbar();
    const field = screen.getByRole("textbox", { name: "Rechercher dans le stock…" });
    const box = field.closest("label")!;
    expect(field).toHaveFocus();
    expect(box.style.boxShadow).toContain("--focus-bd");
    expect(field.style.boxShadow).toBe("none");
    field.blur();
    await vi.waitFor(() => expect(box.style.boxShadow).toBe(""));
  });
});

describe("GridToolbar — the views as text tabs with their counts", () => {
  it("shows each count in Swiss form, a lower bound as «≥», and marks the current tab", async () => {
    const onSelectView = vi.fn();
    renderToolbar({ onSelectView });
    const group = screen.getByRole("group", { name: "Vues" });
    const all = within(group).getByRole("button", { name: "Tout le stock, 12'482" });
    expect(all).toHaveAttribute("aria-pressed", "true");
    expect(all).toHaveTextContent("Tout le stock12'482");
    expect(within(group).getByRole("button", { name: "Pipeline, ≥ 10'000" })).toHaveAttribute("aria-pressed", "false");
    // A view whose count the caller does not know shows none.
    expect(within(group).getByRole("button", { name: "Mes voitures" })).toHaveTextContent(/^Mes voitures$/);

    await userEvent.click(within(group).getByRole("button", { name: "Pipeline, ≥ 10'000" }));
    expect(onSelectView).toHaveBeenCalledWith("pipeline");
  });

  it("marks no tab while the grid shows no view (a link's own filters)", () => {
    renderToolbar({ activeViewId: null });
    for (const tab of within(screen.getByRole("group", { name: "Vues" })).getAllByRole("button")) {
      expect(tab).toHaveAttribute("aria-pressed", "false");
    }
  });
});

describe("GridToolbar — «Filter» with the count of filters set", () => {
  it("reads its count out and opens the caller's panel", async () => {
    renderToolbar({ filter: { count: 2, panel: <p>Liste des champs</p> } });
    const button = screen.getByRole("button", { name: "Filtre, 2 définis" });
    expect(button).toHaveTextContent("Filtre2");
    await userEvent.click(button);
    expect(await screen.findByText("Liste des champs")).toBeInTheDocument();
  });

  it("shows no count while no filter is set", () => {
    renderToolbar({ filter: { count: 0, panel: <div /> } });
    expect(screen.getByRole("button", { name: "Filtre" })).toHaveTextContent(/^Filtre$/);
  });
});

describe("GridToolbar — «Ansicht»: the page's switches, the row height, the columns", () => {
  it("holds them in that order", async () => {
    renderToolbar({ switches: [{ id: "kpi", label: "Chiffres clés", hint: "Valeur du stock au-dessus de la liste", checked: true, onChange: () => {} }] });
    await userEvent.click(screen.getByRole("button", { name: "Affichage" }));
    const kpi = await screen.findByRole("switch", { name: /Chiffres clés/ });
    const rowHeight = screen.getByRole("group", { name: "Hauteur des lignes" });
    const columns = screen.getByRole("group", { name: "Colonnes" });
    expect(follows(kpi, rowHeight)).toBe(true);
    expect(follows(rowHeight, columns)).toBe(true);
  });

  it("turns a page's switch over", async () => {
    const onChange = vi.fn();
    renderToolbar({ switches: [{ id: "kpi", label: "Chiffres clés", checked: true, onChange }] });
    await userEvent.click(screen.getByRole("button", { name: "Affichage" }));
    const kpi = await screen.findByRole("switch", { name: "Chiffres clés" });
    expect(kpi).toHaveAttribute("aria-checked", "true");
    await userEvent.click(kpi);
    expect(onChange).toHaveBeenCalledWith(false);
  });

  it("offers two row heights, compact and roomy; a stored «comfortable» reads as roomy", async () => {
    renderToolbar({ initialDensity: "comfortable" });
    await userEvent.click(screen.getByRole("button", { name: "Affichage" }));
    const group = await screen.findByRole("group", { name: "Hauteur des lignes" });
    expect(within(group).getAllByRole("button")).toHaveLength(2);
    expect(within(group).getByRole("button", { name: "Aérée" })).toHaveAttribute("aria-pressed", "true");
    expect(within(group).getByRole("button", { name: "Compacte" })).toHaveAttribute("aria-pressed", "false");

    await userEvent.click(within(group).getByRole("button", { name: "Compacte" }));
    expect(screen.getByTestId("density")).toHaveTextContent("compact");
    await userEvent.click(within(group).getByRole("button", { name: "Aérée" }));
    expect(screen.getByTestId("density")).toHaveTextContent("default");
  });

  it("holds the column chooser: a column shown or hidden there changes the layout", async () => {
    const onLayout = vi.fn();
    renderToolbar({ onLayout });
    await userEvent.click(screen.getByRole("button", { name: "Affichage" }));
    const columns = await screen.findByRole("group", { name: "Colonnes" });
    await userEvent.click(within(columns).getByRole("checkbox", { name: "Couleur" }));
    expect(onLayout).toHaveBeenLastCalledWith(expect.objectContaining({ hidden: [] }));
    expect(within(columns).getByRole("checkbox", { name: /Numéro/ })).toBeDisabled();
  });

  it("has no column section on a grid without a chooser", async () => {
    renderToolbar({ columns: undefined });
    await userEvent.click(screen.getByRole("button", { name: "Affichage" }));
    await screen.findByRole("group", { name: "Hauteur des lignes" });
    expect(screen.queryByRole("group", { name: "Colonnes" })).not.toBeInTheDocument();
  });

  it("takes the focus in when opened from the keyboard, and gives it back to «Ansicht» on Escape", async () => {
    renderToolbar();
    const button = screen.getByRole("button", { name: "Affichage" });
    button.focus();
    await userEvent.keyboard("{Enter}");
    const menu = (await screen.findByRole("group", { name: "Hauteur des lignes" })).parentElement!.parentElement!;
    // The menu is drawn in a portal at the end of the page: without taking the focus in, Tab
    // from «Ansicht» would never reach it.
    await vi.waitFor(() => expect(menu.contains(document.activeElement)).toBe(true));
    await userEvent.keyboard("{Escape}");
    await vi.waitFor(() => expect(screen.queryByRole("group", { name: "Hauteur des lignes" })).not.toBeInTheDocument());
    expect(button).toHaveFocus();
  });
});

describe("GridToolbar — the search and the Esc chain, as the old action bar (KAN-605, KAN-1101)", () => {
  it("is focused on load; Escape clears a typed search first, then the selection", async () => {
    const onClear = vi.fn();
    renderToolbar({ selection: { count: 3, onClear } });
    const search = screen.getByRole("textbox", { name: "Rechercher dans le stock…" });
    expect(search).toHaveFocus();
    expect(search).toHaveAttribute("data-shortcut", "search");

    await userEvent.type(search, "golf");
    await userEvent.keyboard("{Escape}");
    expect(search).toHaveValue("");
    expect(onClear).not.toHaveBeenCalled();

    await userEvent.keyboard("{Escape}");
    expect(onClear).toHaveBeenCalledTimes(1);
  });
});

describe("DataGrid — the toolbar line sits first on the grid's own card", () => {
  it("draws `toolbar` above the headings, inside the card", () => {
    render(
      <MantineProvider theme={testTheme}>
        <DataGrid
          columns={[{ id: "make", header: "Marque", accessorKey: "make" }]}
          rows={[{ id: "1", make: "Škoda" }]}
          getRowId={(row) => row.id}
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
          emptyState={{ icon: null, title: "Rien", description: "Aucun véhicule" }}
          labels={FR_DATA_GRID_LABELS}
          toolbar={<div data-testid="toolbar-line" />}
        />
      </MantineProvider>,
    );
    const line = screen.getByTestId("toolbar-line");
    const table = screen.getByRole("table");
    expect(follows(line, table)).toBe(true);
    // The same card: the line and the table share the card as their nearest common box.
    expect(line.parentElement).toBe(table.parentElement?.parentElement);
  });
});

// KAN-1284 (Anto, 21.12.2026, option 1): «+ Ansicht speichern» at the end of the tabs, a user's
// own views as tabs after the standard ones (★ on the default), and on each own tab a «⋯» with
// «Als Standard» and «Löschen», which asks before deleting. Standard views have no «⋯».
describe("GridToolbar — a user's own views on the line (KAN-1284)", () => {
  const OWN: GridToolbarView[] = [
    { id: "all", label: "Tout le stock", count: 30 },
    { id: "v1", label: "Mes occasions", count: 7, own: true, isDefault: true },
    { id: "v2", label: "Sans photos", count: 2, own: true },
  ];
  const handlers = () => ({ onSave: vi.fn(), onSetDefault: vi.fn(), onDelete: vi.fn() });

  it("puts «Enregistrer la vue» after the last tab, and none without `ownViews`", () => {
    const { unmount } = renderToolbar({ views: OWN, ownViews: handlers() });
    const tabs = screen.getByRole("group", { name: "Vues" });
    const save = within(tabs).getByRole("button", { name: "Enregistrer la vue" });
    const lastTab = tabs.querySelector('[data-view-tab="v2"]') as Element;
    expect(follows(lastTab, save)).toBe(true);
    unmount();
    renderToolbar({ views: OWN });
    expect(screen.queryByRole("button", { name: "Enregistrer la vue" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Actions pour « Mes occasions »" })).toBeNull();
  });

  it("asks for a name and saves the current view under it", async () => {
    const user = userEvent.setup();
    const h = handlers();
    renderToolbar({ views: OWN, ownViews: h });
    await user.click(screen.getByRole("button", { name: "Enregistrer la vue" }));
    const name = screen.getByRole("textbox", { name: "Nom de la vue" });
    expect(name).toHaveFocus();
    await user.click(screen.getByRole("button", { name: "Enregistrer" }));
    expect(h.onSave).not.toHaveBeenCalled();
    await user.type(name, "  Leasing ouvert  {Enter}");
    expect(h.onSave).toHaveBeenCalledWith("Leasing ouvert");
    expect(screen.queryByRole("textbox", { name: "Nom de la vue" })).toBeNull();
  });

  it("marks the default own view with ★, read out as its name, and gives only own tabs a «⋯»", () => {
    const { unmount } = renderToolbar({ views: OWN, ownViews: handlers() });
    // The ★ is drawn, silent; the tab says it is the default, before its count.
    const defaultTab = screen.getByRole("button", { name: "Mes occasions, vue par défaut, 7" });
    expect(defaultTab.querySelector("svg")).not.toBeNull();
    expect(screen.getByRole("button", { name: "Sans photos, 2" }).querySelector("svg")).toBeNull();
    expect(screen.getByRole("button", { name: "Actions pour « Mes occasions »" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Actions pour « Sans photos »" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Actions pour « Tout le stock »" })).toBeNull();
    unmount();
    // Without a count the tab still says so.
    renderToolbar({ views: [{ id: "v1", label: "Mes occasions", own: true, isDefault: true }], ownViews: handlers() });
    expect(screen.getByRole("button", { name: "Mes occasions, vue par défaut" })).toBeInTheDocument();
  });

  it("«Définir par défaut» stars an own view; on the default one it is «Ne plus utiliser par défaut»", async () => {
    const user = userEvent.setup();
    const h = handlers();
    renderToolbar({ views: OWN, ownViews: h });
    await user.click(screen.getByRole("button", { name: "Actions pour « Sans photos »" }));
    await user.click(screen.getByRole("button", { name: "Définir par défaut" }));
    expect(h.onSetDefault).toHaveBeenCalledWith("v2");
    await user.click(screen.getByRole("button", { name: "Actions pour « Mes occasions »" }));
    await user.click(screen.getByRole("button", { name: "Ne plus utiliser par défaut" }));
    expect(h.onSetDefault).toHaveBeenLastCalledWith(null);
  });

  it("«Supprimer» asks first; «Annuler» keeps the view, the second «Supprimer» deletes it", async () => {
    const user = userEvent.setup();
    const h = handlers();
    renderToolbar({ views: OWN, ownViews: h });
    await user.click(screen.getByRole("button", { name: "Actions pour « Sans photos »" }));
    await user.click(screen.getByRole("button", { name: "Supprimer" }));
    expect(h.onDelete).not.toHaveBeenCalled();
    expect(screen.getByText("Supprimer la vue « Sans photos » ?")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Annuler" }));
    expect(h.onDelete).not.toHaveBeenCalled();
    expect(screen.queryByText("Supprimer la vue « Sans photos » ?")).toBeNull();
    await user.click(screen.getByRole("button", { name: "Actions pour « Sans photos »" }));
    await user.click(screen.getByRole("button", { name: "Supprimer" }));
    await user.click(screen.getByRole("button", { name: "Supprimer" }));
    expect(h.onDelete).toHaveBeenCalledWith("v2");
  });

  it("the question gives «Annuler» the focus: Enter twice never deletes", async () => {
    const user = userEvent.setup();
    const h = handlers();
    renderToolbar({ views: OWN, ownViews: h });
    await user.click(screen.getByRole("button", { name: "Actions pour « Sans photos »" }));
    await user.click(screen.getByRole("button", { name: "Supprimer" }));
    expect(screen.getByRole("button", { name: "Annuler" })).toHaveFocus();
    await user.keyboard("{Enter}");
    expect(h.onDelete).not.toHaveBeenCalled();
    expect(screen.queryByText("Supprimer la vue « Sans photos » ?")).toBeNull();
  });

  it("after a view is deleted, its tab is gone and the first tab has the focus", async () => {
    const user = userEvent.setup();
    function WithOwnViews() {
      const [views, setViews] = useState(OWN);
      return (
        <Toolbar
          views={views}
          ownViews={{ onSave: () => {}, onSetDefault: () => {}, onDelete: (id) => setViews((v) => v.filter((x) => x.id !== id)) }}
        />
      );
    }
    render(
      <MantineProvider theme={testTheme}>
        <WithOwnViews />
      </MantineProvider>,
    );
    await user.click(screen.getByRole("button", { name: "Actions pour « Sans photos »" }));
    await user.click(screen.getByRole("button", { name: "Supprimer" }));
    await user.click(screen.getByRole("button", { name: "Supprimer" }));
    expect(screen.queryByRole("button", { name: "Sans photos, 2" })).toBeNull();
    await waitFor(() => expect(screen.getByRole("button", { name: "Tout le stock, 30" })).toHaveFocus());
  });

  it("opening an own tab's «⋯» does not select the tab", async () => {
    const user = userEvent.setup();
    const onSelectView = vi.fn();
    renderToolbar({ views: OWN, ownViews: handlers(), onSelectView });
    await user.click(screen.getByRole("button", { name: "Actions pour « Sans photos »" }));
    expect(onSelectView).not.toHaveBeenCalled();
  });
});
