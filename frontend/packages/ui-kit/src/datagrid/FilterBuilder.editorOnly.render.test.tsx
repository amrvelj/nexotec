// @vitest-environment jsdom
import { describe, expect, it, vi } from "vitest";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MantineProvider } from "@mantine/core";
import { FilterBuilder } from "./FilterBuilder";
import type { FilterFieldDef, FilterPredicate } from "./filterPredicate";
import { FR_FILTER_BUILDER_LABELS } from "../test/frenchLabels";
import { testTheme } from "../test/testTheme";

// KAN-1204 (UIR-01 PR 3a; ADR-397): a set, a date's bounds and «Nur leere» are the one filter
// editor's. The older Filter Builder, still on the lists not yet moved (UIR-02…04), neither offers
// them nor opens one to edit: a link or a view may hold one, and it is shown and removable.

const BOUGHT: FilterFieldDef = {
  id: "bought",
  label: "Acheté",
  type: "date",
  conditions: ["on", "before", "atLeast", "atMost", "between", "isEmpty"],
};
const STATUS: FilterFieldDef = {
  id: "status",
  label: "Statut",
  type: "select",
  conditions: ["is", "in"],
  options: [
    { value: "new", label: "Neuf" },
    { value: "used", label: "Occasion" },
  ],
};
const IN_SET: FilterPredicate = { id: "s", fieldId: "status", type: "select", condition: "in", values: ["new", "used"] };

function renderBuilder(predicates: FilterPredicate[]) {
  const onChange = vi.fn();
  render(
    <MantineProvider theme={testTheme}>
      <FilterBuilder fields={[BOUGHT, STATUS]} predicates={predicates} onChange={onChange} labels={FR_FILTER_BUILDER_LABELS} />
    </MantineProvider>,
  );
  return onChange;
}

describe("FilterBuilder — the one filter editor's conditions (KAN-1204)", () => {
  it("offers a date's older conditions only", async () => {
    renderBuilder([]);
    await userEvent.click(screen.getByRole("button", { name: /Nouveau filtre/ }));
    const [, conditionSelect] = screen.getAllByRole("combobox");
    expect(within(conditionSelect).getAllByRole("option").map((o) => o.getAttribute("value"))).toEqual(["on", "before"]);
  });

  it("shows a set from a link with its values, removable but not edited here", async () => {
    const onChange = renderBuilder([IN_SET]);
    expect(screen.getByText("Statut : Neuf, Occasion")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Modifier le filtre" })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Supprimer le filtre" }));
    expect(onChange).toHaveBeenLastCalledWith([]);
  });
});
