// @vitest-environment jsdom
import { useState } from "react";
import { describe, expect, it } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MantineProvider } from "@mantine/core";
import { GridFilterPanel } from "./GridFilterPanel";
import { GridToolbar } from "./GridToolbar";
import { FilterEditor } from "./FilterEditor";
import type { FilterFieldDef, FilterPredicate } from "./filterPredicate";
import { FR_FILTER_EDITOR_LABELS, FR_GRID_FILTER_PANEL_LABELS, FR_GRID_TOOLBAR_LABELS } from "../test/frenchLabels";
import { testTheme } from "../test/testTheme";

// KAN-1204 PR 3d (ADR-377 (2)): «Filter» lists the fields under «Filtern nach», a ● beside a
// filtered one; picking one opens the same editor with «‹ Alle Felder» back. French labels: a
// string the kit ships of its own would show.

const STATUS: FilterFieldDef = {
  id: "status",
  label: "Statut",
  type: "select",
  conditions: ["is", "in"],
  options: [{ value: "new", label: "Neuf" }],
};
const KM: FilterFieldDef = { id: "km", label: "km", type: "number", conditions: ["atLeast", "atMost", "between"] };

function Toolbar({ start = [] }: { start?: FilterPredicate[] }) {
  const [predicates, setPredicates] = useState<FilterPredicate[]>(start);
  return (
    <GridToolbar
      views={[]}
      activeViewId={null}
      onSelectView={() => {}}
      searchValue=""
      onSearchChange={() => {}}
      searchPlaceholder="Rechercher"
      filter={{
        count: predicates.length,
        panel: (close) => (
          <GridFilterPanel
            fields={[STATUS, KM]}
            predicates={predicates}
            onClose={close}
            renderEditor={(fieldId, nav) => (
              <FilterEditor
                field={fieldId === "km" ? KM : STATUS}
                predicate={predicates.find((p) => p.fieldId === fieldId)}
                onChange={(next) => setPredicates((ps) => [...ps.filter((p) => p.fieldId !== fieldId), ...(next ? [next] : [])])}
                onBack={nav.onBack}
                onClose={nav.onClose}
                labels={FR_FILTER_EDITOR_LABELS}
              />
            )}
            labels={FR_GRID_FILTER_PANEL_LABELS}
          />
        ),
      }}
      density="default"
      onDensityChange={() => {}}
      onRefresh={() => {}}
      labels={FR_GRID_TOOLBAR_LABELS}
    />
  );
}

const renderToolbar = (start?: FilterPredicate[]) =>
  render(
    <MantineProvider theme={testTheme}>
      <Toolbar start={start} />
    </MantineProvider>,
  );

const SET: FilterPredicate = { id: "p", fieldId: "status", type: "select", condition: "in", values: ["new"] };

describe("«Filter»'s field list (KAN-1204 PR 3d)", () => {
  it("lists the fields under «Filtern nach», a filtered one marked", async () => {
    const user = userEvent.setup();
    renderToolbar([SET]);
    await user.click(screen.getByRole("button", { name: /Filtre/ }));
    const list = await screen.findByRole("group", { name: "Filtrer par" });
    expect(list.textContent).toBe("Filtrer parStatut●km");
    expect(screen.getByRole("button", { name: "Statut, filtré" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "km" })).toBeTruthy();
  });

  it("opens the editor for the field picked; «‹ Alle Felder» returns to the list and to that field", async () => {
    const user = userEvent.setup();
    renderToolbar();
    await user.click(screen.getByRole("button", { name: "Filtre" }));
    await user.click(await screen.findByRole("button", { name: "km" }));
    expect(screen.getByRole("group", { name: "km" })).toBeTruthy();
    await user.click(screen.getByRole("button", { name: "Tous les champs" }));
    await waitFor(() => expect(document.activeElement).toBe(screen.getByRole("button", { name: "km" })));
  });

  it("an edit marks the field; the editor's close closes «Filter» and returns the focus to it", async () => {
    const user = userEvent.setup();
    renderToolbar();
    const filter = screen.getByRole("button", { name: "Filtre" });
    await user.click(filter);
    await user.click(await screen.findByRole("button", { name: "Statut" }));
    await user.click(screen.getByRole("checkbox", { name: "Neuf" }));
    await user.click(screen.getByRole("button", { name: "Tous les champs" }));
    expect(await screen.findByRole("button", { name: "Statut, filtré" })).toBeTruthy();
    await user.click(screen.getByRole("button", { name: "Statut, filtré" }));
    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("group", { name: "Statut" })).toBeNull());
    await waitFor(() => expect(document.activeElement).toBe(screen.getByRole("button", { name: /Filtre/ })));
  });
});
