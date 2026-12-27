// @vitest-environment jsdom
import { useState } from "react";
import { beforeAll, describe, expect, it } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MantineProvider } from "@mantine/core";
import { GridFilterPanel, gridFilterChips } from "./GridFilterPanel";
import { GridToolbar } from "./GridToolbar";
import { FilterEditor } from "./FilterEditor";
import type { FilterFieldDef, FilterPredicate } from "./filterPredicate";
import { FR_CONDITION_LABELS, FR_DATE_INPUT_LABELS, FR_FILTER_EDITOR_LABELS, FR_GRID_FILTER_PANEL_LABELS, FR_GRID_TOOLBAR_LABELS } from "../test/frenchLabels";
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
const BOUGHT: FilterFieldDef = { id: "bought", label: "Acheté", type: "date", conditions: ["atLeast", "atMost", "between", "isEmpty"] };

function Toolbar({ start = [], fields = [STATUS, KM] }: { start?: FilterPredicate[]; fields?: FilterFieldDef[] }) {
  const [predicates, setPredicates] = useState<FilterPredicate[]>(start);
  return (
    <GridToolbar
      views={[]}
      activeViewId={null}
      onSelectView={() => {}}
      search={{ value: "", onChange: () => {}, placeholder: "Rechercher" }}
      filter={{
        count: predicates.length,
        chips: gridFilterChips(predicates, fields, FR_CONDITION_LABELS, (id) => setPredicates((ps) => ps.filter((p) => p.fieldId !== id))),
        onClearAll: () => setPredicates([]),
        panel: (close, fieldId) => (
          <GridFilterPanel
            fields={fields}
            predicates={predicates}
            onClose={close}
            initialFieldId={fieldId}
            renderEditor={(fieldId, nav) => (
              <FilterEditor
                field={fields.find((f) => f.id === fieldId)!}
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

const renderToolbar = (start?: FilterPredicate[], fields?: FilterFieldDef[]) =>
  render(
    <MantineProvider theme={testTheme}>
      <Toolbar start={start} fields={fields} />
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

const KM_MAX: FilterPredicate = { id: "q", fieldId: "km", type: "number", condition: "atMost", value: 50000 };

describe("the chips line (KAN-1204 PR 3e)", () => {
  const line = () => document.querySelector("[data-grid-filter-chips]");

  it("shows only while a filter is set: one chip per filter in the user's words, then «Alle entfernen»", () => {
    renderToolbar();
    expect(line()).toBeNull();
    cleanup();
    renderToolbar([SET, KM_MAX]);
    expect(within(line() as HTMLElement).getAllByRole("button").map((b) => b.getAttribute("aria-label") ?? b.textContent)).toEqual([
      FR_CONDITION_LABELS.predicateText.in({ field: "Statut", value: "Neuf", days: 0 }),
      "Retirer le filtre : Statut",
      FR_CONDITION_LABELS.predicateText.atMost({ field: "km", value: "50'000", days: 0 }),
      "Retirer le filtre : km",
      "Tout retirer",
    ]);
  });

  it("a chip's ✕ removes its filter, the focus going to the chip in its place, then to «Filter»", async () => {
    const user = userEvent.setup();
    renderToolbar([SET, KM_MAX]);
    await user.click(screen.getByRole("button", { name: "Retirer le filtre : Statut" }));
    expect(screen.queryByRole("button", { name: "Retirer le filtre : Statut" })).toBeNull();
    await waitFor(() => expect(document.activeElement?.textContent).toContain("km"));
    await user.click(screen.getByRole("button", { name: "Retirer le filtre : km" }));
    expect(line()).toBeNull();
    await waitFor(() => expect(document.activeElement).toBe(screen.getByRole("button", { name: "Filtre" })));
  });

  it("a filter without an editor (KAN-1668): its text is no button, its ✕ removes it and the focus goes on to the next chip", async () => {
    const user = userEvent.setup();
    function LinkSet() {
      const [names, setNames] = useState(["Contact", "Client", "km"]);
      return (
        <GridToolbar
          views={[]}
          activeViewId={null}
          onSelectView={() => {}}
          filter={{
            count: names.length,
            chips: names.map((name) => ({ fieldId: name, field: name, label: `${name} : X`, editable: name === "km", onRemove: () => setNames((ns) => ns.filter((n) => n !== name)) })),
            panel: null,
          }}
          density="default"
          onDensityChange={() => {}}
          onRefresh={() => {}}
          labels={FR_GRID_TOOLBAR_LABELS}
        />
      );
    }
    render(<MantineProvider theme={testTheme}><LinkSet /></MantineProvider>);
    expect(screen.getByText("Contact : X")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Contact : X" })).toBeNull();
    await user.click(screen.getByRole("button", { name: "Retirer le filtre : Contact" }));
    expect(screen.queryByText("Contact : X")).toBeNull();
    // The next chip has no editor either: its ✕ is its first control.
    await waitFor(() => expect(document.activeElement).toBe(screen.getByRole("button", { name: "Retirer le filtre : Client" })));
    await user.click(screen.getByRole("button", { name: "Retirer le filtre : Client" }));
    await waitFor(() => expect(document.activeElement).toBe(screen.getByRole("button", { name: "km : X" })));
  });

  it("«Alle entfernen» removes every filter and the line with them", async () => {
    const user = userEvent.setup();
    renderToolbar([SET, KM_MAX]);
    await user.click(screen.getByRole("button", { name: "Tout retirer" }));
    expect(line()).toBeNull();
    expect(screen.getByRole("button", { name: "Filtre" })).toBeTruthy();
    await waitFor(() => expect(document.activeElement).toBe(screen.getByRole("button", { name: "Filtre" })));
  });

  it("a chip clicked while «Filter» is open shows its own field's editor, not the panel's last one (review of 2877e4b)", async () => {
    const user = userEvent.setup();
    renderToolbar([SET, KM_MAX]);
    await user.click(screen.getByRole("button", { name: /^Filtre/ }));
    expect(await screen.findByRole("group", { name: "Filtrer par" })).toBeTruthy();
    // A click with no pointer-down before it: the popover stays open, as while it is still closing.
    const chip = (name: RegExp) => within(line() as HTMLElement).getByRole("button", { name });
    fireEvent.click(chip(/^km/));
    expect(await screen.findByRole("group", { name: "km" })).toBeTruthy();
    fireEvent.click(chip(/^Statut/));
    expect(await screen.findByRole("group", { name: "Statut" })).toBeTruthy();
    expect(screen.queryByRole("group", { name: "km" })).toBeNull();
  });

  it("Escape in a chip's editor closes «Filter» and returns the focus to the chip", async () => {
    const user = userEvent.setup();
    renderToolbar([SET, KM_MAX]);
    const chip = within(line() as HTMLElement).getByRole("button", { name: /^km/ });
    await user.click(chip);
    expect(await screen.findByRole("group", { name: "km" })).toBeTruthy();
    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("group", { name: "km" })).toBeNull());
    await waitFor(() => expect(document.activeElement).toBe(chip));
  });

  it("a chip's text edits its filter: «Filter» opens on that field's editor, «‹ Alle Felder» leads to the list", async () => {
    const user = userEvent.setup();
    renderToolbar([SET, KM_MAX]);
    await user.click(within(line() as HTMLElement).getByRole("button", { name: /^km/ }));
    expect(await screen.findByRole("group", { name: "km" })).toBeTruthy();
    expect((screen.getByLabelText("au plus") as HTMLInputElement).value).toBe("50'000");
    await user.click(screen.getByRole("button", { name: "Tous les champs" }));
    expect(await screen.findByRole("group", { name: "Filtrer par" })).toBeTruthy();
  });
});

// KAN-1692 (Anto, 26.12.2026: «yes give it the calendar»): a date bound is the kit's date field. The
// calendar is a popup inside «Filter»'s popover: what closes it must not close the panel (KAN-605,
// KAN-1045's case for the old filter panel, dropped with it in KAN-1207).
describe("a day bound's calendar inside «Filter» (KAN-1692)", () => {
  beforeAll(() => import("../components/DateCalendar"));

  const openBought = async (start?: FilterPredicate[]) => {
    const user = userEvent.setup();
    renderToolbar(start, [STATUS, BOUGHT]);
    await user.click(screen.getByRole("button", { name: /^Filtre/ }));
    await user.click(await screen.findByRole("button", { name: /Acheté/ }));
    return user;
  };
  const panel = () => screen.queryByRole("group", { name: "Acheté" });
  const low = () => screen.getByLabelText<HTMLInputElement>("au moins");
  const day = (name: string) => screen.findByRole("button", { name });
  const chips = () => [...document.querySelectorAll("[data-chip-edit]")].map((c) => c.textContent);

  it("picking a day applies the bound and leaves the panel open", async () => {
    const user = await openBought();
    await user.type(low(), "12.03.2026");
    await user.click(screen.getAllByRole("button", { name: FR_DATE_INPUT_LABELS.openCalendar })[0]);
    expect(await screen.findByRole("dialog", { name: FR_DATE_INPUT_LABELS.calendar })).toBeTruthy();
    await user.click(await day("vendredi 20 mars 2026"));
    expect(low().value).toBe("20.03.2026");
    expect(chips()).toEqual([FR_CONDITION_LABELS.predicateText.atLeast({ field: "Acheté", value: "20.03.2026", days: 0 })]);
    expect(panel()).toBeTruthy();
    expect(screen.queryByRole("dialog", { name: FR_DATE_INPUT_LABELS.calendar })).toBeNull();
  });

  it("Escape closes the calendar first and gives the field the focus; the next one closes the panel", async () => {
    const user = await openBought();
    await user.type(low(), "12.03.2026{ArrowDown}");
    await waitFor(async () => expect(document.activeElement).toBe(await day("jeudi 12 mars 2026")));
    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog", { name: FR_DATE_INPUT_LABELS.calendar })).toBeNull());
    expect(panel()).toBeTruthy();
    expect(document.activeElement).toBe(low());
    await user.keyboard("{Escape}");
    await waitFor(() => expect(panel()).toBeNull());
    await waitFor(() => expect(document.activeElement).toBe(screen.getByRole("button", { name: /^Filtre,/ })));
  });

  it("a press on the panel beside the calendar closes the calendar alone", async () => {
    const user = await openBought();
    await user.click(screen.getAllByRole("button", { name: FR_DATE_INPUT_LABELS.openCalendar })[1]);
    await screen.findByRole("dialog", { name: FR_DATE_INPUT_LABELS.calendar });
    await user.click(screen.getByText(FR_FILTER_EDITOR_LABELS.dateHint));
    await waitFor(() => expect(screen.queryByRole("dialog", { name: FR_DATE_INPUT_LABELS.calendar })).toBeNull());
    expect(panel()).toBeTruthy();
  });

  it("the two calendar buttons are told apart by their bound", async () => {
    await openBought();
    const [first, second] = screen.getAllByRole("button", { name: FR_DATE_INPUT_LABELS.openCalendar });
    expect(first).toHaveAccessibleDescription("au moins");
    expect(second).toHaveAccessibleDescription("au plus");
  });
});
