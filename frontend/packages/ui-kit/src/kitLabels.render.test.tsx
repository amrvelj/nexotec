// @vitest-environment jsdom
import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MantineProvider } from "@mantine/core";
import type { FilterPredicate } from "./datagrid/filterPredicate";
import { RepeatableRowGroup } from "./components/RepeatableRowGroup";
import { OverlayProvider, useOverlay } from "./shell/Overlay";
import { GridToolbar } from "./datagrid/GridToolbar";
import { SelectionBar } from "./datagrid/SelectionBar";
import { GridFilterPanel, gridFilterChips } from "./datagrid/GridFilterPanel";
import { FilterEditor } from "./datagrid/FilterEditor";
import {
  FORMER_ENGLISH_DEFAULTS,
  FR_CONDITION_LABELS,
  FR_FILTER_EDITOR_LABELS,
  FR_GRID_FILTER_PANEL_LABELS,
  FR_GRID_TOOLBAR_LABELS,
  FR_REPEATABLE_ROW_LABELS,
} from "./test/frenchLabels";
import { testTheme } from "./test/testTheme";

// KAN-364 — the old filter controls, RepeatableRowGroup and the Overlay
// merged English defaults under optional labels, and hardcoded some
// accessible names no caller could override ("Edit filter", "Delete view",
// "Close"). Their labels are required now; given French ones, nothing they
// render or announce may be one of the former English defaults. A condition's
// name and a filter's text are labels too since KAN-415. The old controls left
// the kit with KAN-1207; the toolbar line, its filter panel, the one filter
// editor and the chips line took their place and are held here the same way.

const FIELD = { id: "canton", label: "Canton", type: "text" as const };
const PREDICATE: FilterPredicate = { id: "p1", fieldId: "canton", type: "text", condition: "contains", value: "ZH" };

/** Every visible text node and every accessible name in the document. */
function renderedStrings(): string[] {
  const texts: string[] = [];
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    const text = node.textContent?.trim();
    if (text) texts.push(text);
  }
  document.body.querySelectorAll("[aria-label], [placeholder]").forEach((el) => {
    texts.push(el.getAttribute("aria-label") ?? "", el.getAttribute("placeholder") ?? "");
  });
  return texts.filter(Boolean);
}

const englishLeft = () => renderedStrings().filter((text) => FORMER_ENGLISH_DEFAULTS.test(text));

describe("kit components show none of their former English defaults (KAN-364)", () => {
  it("«Filtre»: the panel, the one filter editor and the chips line are the caller's (KAN-1207)", async () => {
    const user = userEvent.setup();
    const fields = [FIELD];
    render(
      <MantineProvider theme={testTheme}>
        <GridToolbar
          views={[]}
          activeViewId={null}
          onSelectView={() => {}}
          filter={{
            count: 1,
            panel: (close) => (
              <GridFilterPanel
                fields={fields}
                predicates={[PREDICATE]}
                renderEditor={(_, nav) => (
                  <FilterEditor field={FIELD} predicate={PREDICATE} onChange={() => {}} onClose={nav.onClose} onBack={nav.onBack} labels={FR_FILTER_EDITOR_LABELS} />
                )}
                onClose={close}
                labels={FR_GRID_FILTER_PANEL_LABELS}
              />
            ),
            chips: gridFilterChips([PREDICATE], fields, FR_CONDITION_LABELS, () => {}),
            onClearAll: () => {},
          }}
          density="default"
          onDensityChange={() => {}}
          onRefresh={() => {}}
          labels={FR_GRID_TOOLBAR_LABELS}
        />
      </MantineProvider>,
    );
    // KAN-415: the chip's text is the caller's template, in French.
    expect(screen.getByText("Canton : contient ZH")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: FR_GRID_TOOLBAR_LABELS.removeFilter("Canton") })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: FR_GRID_TOOLBAR_LABELS.clearAllFilters })).toBeInTheDocument();
    expect(englishLeft()).toEqual([]);

    await user.click(screen.getByRole("button", { name: FR_GRID_TOOLBAR_LABELS.filterWithCount(1) }));
    expect(await screen.findByText(FR_GRID_FILTER_PANEL_LABELS.filterBy)).toBeInTheDocument();
    expect(englishLeft()).toEqual([]);
    await user.click(screen.getByRole("button", { name: FR_GRID_FILTER_PANEL_LABELS.filtered("Canton") }));
    expect(await screen.findByRole("button", { name: FR_FILTER_EDITOR_LABELS.removeFilter })).toBeInTheDocument();
    expect(englishLeft()).toEqual([]);
  });

  it("RepeatableRowGroup: the row, its menu and the add row are the caller's", async () => {
    const user = userEvent.setup();
    render(
      <MantineProvider theme={testTheme}>
        <RepeatableRowGroup
          mode="detail"
          label="Téléphones"
          valueLabel="Numéro"
          addLabel="Ajouter un téléphone"
          formerLabel="Anciens"
          typeOptions={[{ value: "mobile", label: "Mobile" }]}
          defaultType="mobile"
          rows={[{ id: "r1", type: "mobile", value: "+41791234567", isPrimary: true, consentGranted: false }]}
          renderValueEditor={(value, onChange) => <input aria-label="Numéro" value={value} onChange={(e) => onChange(e.target.value)} />}
          onCreate={async () => {}}
          onUpdate={async () => {}}
          onDelete={async () => {}}
          labels={FR_REPEATABLE_ROW_LABELS}
        />
      </MantineProvider>,
    );
    expect(screen.getByText("Consentement")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Actions de la ligne Téléphones" }));
    expect(await screen.findByText("Plus valable")).toBeInTheDocument();
    expect(screen.getByText("Ne fonctionne pas")).toBeInTheDocument();
    await user.keyboard("{Escape}");

    await user.click(screen.getByRole("button", { name: /Ajouter un téléphone/ }));
    expect(screen.getByRole("button", { name: "Enregistrer" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Annuler" })).toBeInTheDocument();
    expect(englishLeft()).toEqual([]);
  });

  it("GridToolbar (KAN-1204): its tabs, «Filter», «Ansicht» and what the menu holds are the caller's", async () => {
    const user = userEvent.setup();
    render(
      <MantineProvider theme={testTheme}>
        <GridToolbar
          views={[{ id: "all", label: "Tous", count: 30 }]}
          activeViewId="all"
          onSelectView={() => {}}
          search={{ value: "", onChange: () => {}, placeholder: "Rechercher des véhicules…" }}
          filter={{ count: 1, panel: <p>Champs</p> }}
          switches={[{ id: "kpi", label: "Chiffres clés", checked: true, onChange: () => {} }]}
          density="default"
          onDensityChange={() => {}}
          columns={{
            registry: [{ id: "make", label: "Marque", defaultVisible: true }],
            layout: { order: ["make"], hidden: [], pinnedLeft: [], widths: {} },
            onLayoutChange: () => {},
          }}
          onRefresh={() => {}}
          labels={FR_GRID_TOOLBAR_LABELS}
        />
      </MantineProvider>,
    );
    await user.click(screen.getByRole("button", { name: "Affichage" }));
    expect(await screen.findByRole("button", { name: "Aérée" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Filtre, 1 définis" })).toBeInTheDocument();
    expect(englishLeft()).toEqual([]);
  });

  it("GridToolbar (KAN-1284): a user's own view, its «⋯» menu, the delete question and the save field are the caller's", async () => {
    const user = userEvent.setup();
    const own = { onSave: () => {}, onSetDefault: () => {}, onDelete: () => {} };
    render(
      <MantineProvider theme={testTheme}>
        <GridToolbar
          views={[
            { id: "all", label: "Tous", count: 30 },
            { id: "v1", label: "Mes occasions", count: 7, own: true, isDefault: true },
          ]}
          activeViewId="all"
          onSelectView={() => {}}
          ownViews={own}
          search={{ value: "", onChange: () => {}, placeholder: "Rechercher des véhicules…" }}
          density="default"
          onDensityChange={() => {}}
          onRefresh={() => {}}
          labels={FR_GRID_TOOLBAR_LABELS}
        />
      </MantineProvider>,
    );
    expect(screen.getByRole("button", { name: "Mes occasions, vue par défaut, 7" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Actions pour « Mes occasions »" }));
    expect(await screen.findByRole("button", { name: "Ne plus utiliser par défaut" })).toBeInTheDocument();
    expect(englishLeft()).toEqual([]);
    await user.click(screen.getByRole("button", { name: "Supprimer" }));
    expect(await screen.findByText("Supprimer la vue « Mes occasions » ?")).toBeInTheDocument();
    expect(englishLeft()).toEqual([]);
    await user.click(screen.getByRole("button", { name: "Annuler" }));
    await user.click(screen.getByRole("button", { name: "Enregistrer la vue" }));
    expect(await screen.findByRole("textbox", { name: "Nom de la vue" })).toBeInTheDocument();
    expect(englishLeft()).toEqual([]);
  });

  it("SelectionBar: the count and the clear button are the caller's", () => {
    render(
      <SelectionBar
        count={3}
        onClear={() => {}}
        actions={[{ label: "Copier les ID", onClick: () => {} }]}
        clearLabel="Effacer la sélection"
        countLabel={(n) => `${n} sélectionnés`}
      />,
    );
    expect(screen.getByText("3 sélectionnés")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Effacer la sélection" })).toBeInTheDocument();
    expect(englishLeft()).toEqual([]);
  });

  it("Overlay: the close button is named by the caller", async () => {
    const user = userEvent.setup();
    function Opener() {
      const overlay = useOverlay();
      return (
        <button type="button" onClick={() => overlay.push({ key: "a", content: <p>Fiche client</p> })}>
          ouvrir
        </button>
      );
    }
    render(
      <OverlayProvider closeLabel="Fermer">
        <Opener />
      </OverlayProvider>,
    );
    await user.click(screen.getByRole("button", { name: "ouvrir" }));
    expect(screen.getByText("Fiche client")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Fermer" }));
    expect(screen.queryByText("Fiche client")).toBeNull();
    expect(englishLeft()).toEqual([]);
  });
});
