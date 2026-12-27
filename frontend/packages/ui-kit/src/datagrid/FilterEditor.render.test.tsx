// @vitest-environment jsdom
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MantineProvider } from "@mantine/core";
import { FilterEditor, parseEditorDay, type FilterEditorProps } from "./FilterEditor";
import { ALL_CONDITIONS_BY_TYPE, EMPTY_SET_VALUE, editorConditionsForField, type FilterFieldDef, type FilterPredicate } from "./filterPredicate";
import { FR_FILTER_EDITOR_LABELS } from "../test/frenchLabels";
import { testTheme } from "../test/testTheme";

// KAN-1204 PR 3c (ADR-377 (2), ADR-397; Anto «A», 2026-12-21): the one filter editor. Its labels
// are French so a string the kit ships of its own would show as an unexpected word.

const STATUS: FilterFieldDef = {
  id: "status",
  label: "Statut",
  type: "select",
  conditions: ["is", "isNot", "in", "isEmpty"],
  options: [
    { value: "new", label: "Neuf" },
    { value: "used", label: "Occasion" },
  ],
};
const KM: FilterFieldDef = { id: "km", label: "km", type: "number", conditions: ["atLeast", "atMost", "between", "isEmpty"] };
const BOUGHT: FilterFieldDef = {
  id: "bought",
  label: "Acheté",
  type: "date",
  conditions: ["atLeast", "atMost", "between", "isEmpty"],
  emptyLabel: "Seulement non achetés",
};
const NOTE: FilterFieldDef = { id: "note", label: "Note", type: "text", conditions: ["contains", "isEmpty"] };
const VIN: FilterFieldDef = { id: "vin", label: "VIN", type: "text", conditions: ["contains"] };
const VAT: FilterFieldDef = { id: "vat", label: "TVA", type: "boolean", conditions: ["is", "isEmpty"] };

function open(props: Partial<FilterEditorProps> & { field: FilterFieldDef }) {
  const onChange = vi.fn();
  const onClose = vi.fn();
  const utils = render(
    <MantineProvider theme={testTheme}>
      <FilterEditor predicate={undefined} onChange={onChange} onClose={onClose} labels={FR_FILTER_EDITOR_LABELS} {...props} />
    </MantineProvider>
  );
  const last = () => onChange.mock.calls.at(-1)?.[0] as FilterPredicate | null;
  return { ...utils, onChange, onClose, last };
}

const strip = (p: FilterPredicate | null) => (p ? { ...p, id: "x" } : p);

/** The editor inside a host that hands every change back as the field's filter, as a grid does. */
function Host(props: Omit<FilterEditorProps, "predicate" | "onChange" | "onClose" | "labels"> & { seen: (p: FilterPredicate | null) => void; start?: FilterPredicate }) {
  const [p, setP] = useState<FilterPredicate | undefined>(props.start);
  return (
    <FilterEditor {...props} predicate={p} onChange={(n) => { props.seen(n); setP(n ?? undefined); }} onClose={() => {}} labels={FR_FILTER_EDITOR_LABELS} />
  );
}
function host(props: Omit<Parameters<typeof Host>[0], "seen">) {
  const seen = vi.fn();
  render(<MantineProvider theme={testTheme}><Host {...props} seen={seen} /></MantineProvider>);
  return () => seen.mock.calls.at(-1)?.[0] as FilterPredicate | null;
}

describe("FilterEditor — a set column (KAN-1204)", () => {
  it("ticks values into one set, «(vide)» among them where a value can be missing, counts beside them", async () => {
    const { last, rerender, onChange, onClose } = open({ field: STATUS, counts: { new: 12, used: 1200, [EMPTY_SET_VALUE]: 3 } });
    expect(screen.getAllByRole("checkbox").map((c) => c.closest("label")!.textContent)).toEqual(["Neuf12", "Occasion1'200", "(vide)3"]);
    await userEvent.click(screen.getByLabelText("Neuf"));
    expect(strip(last())).toEqual({ id: "x", fieldId: "status", type: "select", condition: "in", values: ["new"] });
    const one = last()!;
    rerender(
      <MantineProvider theme={testTheme}>
        <FilterEditor field={STATUS} predicate={one} onChange={onChange} onClose={onClose} labels={FR_FILTER_EDITOR_LABELS} />
      </MantineProvider>
    );
    await userEvent.click(screen.getByLabelText("(vide)"));
    expect(last()).toMatchObject({ id: one.id, condition: "in", values: ["new", EMPTY_SET_VALUE] });
  });

  it("only «(vide)» is «seulement les vides»; nothing ticked is no filter", async () => {
    const { last } = open({ field: STATUS });
    await userEvent.click(screen.getByLabelText("(vide)"));
    expect(last()).toMatchObject({ condition: "isEmpty" });
    const set: FilterPredicate = { id: "s", fieldId: "status", type: "select", condition: "in", values: ["used"] };
    const { last: last2 } = open({ field: STATUS, predicate: set });
    await userEvent.click(screen.getAllByLabelText("Occasion").at(-1)!);
    expect(last2()).toBeNull();
  });

  it("a select without sets holds the one value ticked last; one that is never empty offers no «(vide)»", async () => {
    const one: FilterFieldDef = { ...STATUS, conditions: ["is"] };
    const { last } = open({ field: one });
    expect(screen.queryByLabelText("(vide)")).toBeNull();
    await userEvent.click(screen.getByLabelText("Occasion"));
    expect(last()).toMatchObject({ condition: "is", value: "used" });
  });

  it("a text column with known values is a set too", async () => {
    const place: FilterFieldDef = { id: "place", label: "Site", type: "text", conditions: ["contains", "in"] };
    const { last } = open({ field: place, values: [{ value: "Zurich, Altstetten", label: "Zurich, Altstetten" }], counts: { "Zurich, Altstetten": 4 } });
    expect(screen.getByLabelText("Zurich, Altstetten").closest("label")!.textContent).toBe("Zurich, Altstetten4");
    await userEvent.click(screen.getByLabelText("Zurich, Altstetten"));
    expect(last()).toMatchObject({ condition: "in", values: ["Zurich, Altstetten"] });
  });
});

describe("FilterEditor — a number and a date: both bounds, «seulement les vides»", () => {
  it("one bound is «au moins» or «au plus», both are one range; the first above the second is said and not applied", () => {
    const { last } = open({ field: KM });
    fireEvent.change(screen.getByLabelText("au moins"), { target: { value: "10000" } });
    expect(last()).toMatchObject({ condition: "atLeast", value: 10000 });
    const low: FilterPredicate = { id: "k", fieldId: "km", type: "number", condition: "atLeast", value: 10000 };
    const { last: last2 } = open({ field: KM, predicate: low });
    fireEvent.change(screen.getAllByLabelText("au plus").at(-1)!, { target: { value: "20000" } });
    expect(last2()).toMatchObject({ id: "k", condition: "between", value: 10000, valueTo: 20000 });
    const inverted: FilterPredicate = { ...low, condition: "between", value: 30000, valueTo: 20000 };
    open({ field: KM, predicate: inverted });
    expect(screen.getByRole("alert").textContent).toBe(FR_FILTER_EDITOR_LABELS.invalidRange);
  });

  it("typed left to right, «au moins» then «au plus» is one range; inverted is said and keeps the last valid filter", async () => {
    const last = host({ field: KM });
    await userEvent.type(screen.getByLabelText("au moins"), "10000");
    await userEvent.type(screen.getByLabelText("au plus"), "20000");
    expect(last()).toMatchObject({ condition: "between", value: 10000, valueTo: 20000 });
    expect(screen.queryByRole("alert")).toBeNull();
    await userEvent.clear(screen.getByLabelText("au plus"));
    await userEvent.type(screen.getByLabelText("au plus"), "5");
    expect(screen.getByRole("alert").textContent).toBe(FR_FILTER_EDITOR_LABELS.invalidRange);
    expect(last()).toMatchObject({ condition: "atLeast", value: 10000 });
    expect((screen.getByLabelText("au moins") as HTMLInputElement).value).toBe("10'000");
  });

  it("dates typed one after the other: a half-typed day applies no bound, and the box shows only what applies", async () => {
    const last = host({ field: BOUGHT });
    await userEvent.type(screen.getByLabelText("au moins"), "1.6.2026");
    await userEvent.type(screen.getByLabelText("au plus"), "1.3.2026");
    expect(screen.getByRole("alert")).toBeTruthy();
    expect(last()).toMatchObject({ condition: "atLeast", value: "2026-06-01" });
    await userEvent.clear(screen.getByLabelText("au plus"));
    await userEvent.type(screen.getByLabelText("au plus"), "30.6.");
    expect(last()).toMatchObject({ condition: "atLeast", value: "2026-06-01" });
    await userEvent.type(screen.getByLabelText("au plus"), "2026");
    expect(last()).toMatchObject({ condition: "between", value: "2026-06-01", valueTo: "2026-06-30" });
  });

  it("a year alone is a bound, shown as its day once the field is left (KAN-1692)", async () => {
    const last = host({ field: BOUGHT });
    await userEvent.type(screen.getByLabelText("au moins"), "2024");
    expect(last()).toMatchObject({ condition: "atLeast", value: "2024-01-01" });
    expect((screen.getByLabelText("au moins") as HTMLInputElement).value).toBe("2024");
    await userEvent.type(screen.getByLabelText("au plus"), "2024{Enter}");
    expect(last()).toMatchObject({ condition: "between", value: "2024-01-01", valueTo: "2024-12-31" });
    expect((screen.getByLabelText("au moins") as HTMLInputElement).value).toBe("01.01.2024");
    expect((screen.getByLabelText("au plus") as HTMLInputElement).value).toBe("31.12.2024");
  });

  it("a day edited into one that does not exist keeps the bound applied last and says so once the field is left (KAN-1692)", async () => {
    const last = host({ field: BOUGHT });
    const low = screen.getByLabelText("au moins") as HTMLInputElement;
    await userEvent.type(low, "28.02.2026");
    await userEvent.type(low, "31.02.2026", { initialSelectionStart: 0, initialSelectionEnd: 10 });
    expect(last()).toMatchObject({ condition: "atLeast", value: "2026-02-28" });
    expect(screen.queryByRole("alert")).toBeNull();
    await userEvent.tab();
    expect(screen.getByRole("alert").textContent).toBe(FR_FILTER_EDITOR_LABELS.dateInput.invalid);
    expect(low.value).toBe("31.02.2026");
    await userEvent.clear(low);
    expect(last()).toBeNull();
  });

  it("a field without a range holds one bound: typing one empties the other (ADR-102)", async () => {
    const noRange: FilterFieldDef = { id: "y", label: "Année", type: "number", conditions: ["atLeast", "atMost"] };
    const last = host({ field: noRange });
    await userEvent.type(screen.getByLabelText("au moins"), "2019");
    await userEvent.type(screen.getByLabelText("au plus"), "2024");
    expect(last()).toMatchObject({ condition: "atMost", value: 2024 });
    expect((screen.getByLabelText("au moins") as HTMLInputElement).value).toBe("");
  });

  it("a browser date's «ab» / «bis» (onOrAfter / onOrBefore), one at a time", async () => {
    const browser: FilterFieldDef = { id: "d", label: "Jour", type: "date", conditions: ["onOrAfter", "onOrBefore"] };
    const last = host({ field: browser });
    await userEvent.type(screen.getByLabelText("au moins"), "1.3.2026");
    expect(last()).toMatchObject({ condition: "onOrAfter", value: "2026-03-01" });
    await userEvent.type(screen.getByLabelText("au plus"), "30.6.2026");
    expect(last()).toMatchObject({ condition: "onOrBefore", value: "2026-06-30" });
    expect((screen.getByLabelText("au moins") as HTMLInputElement).value, "low box").toBe("");
  });

  it("a field with one bound shows that one only", () => {
    const atLeastOnly: FilterFieldDef = { id: "z", label: "km", type: "number", conditions: ["atLeast"] };
    host({ field: atLeastOnly });
    expect(screen.getAllByLabelText("au moins")).toHaveLength(1);
    expect(screen.queryByLabelText("au plus")).toBeNull();
  });

  it("a date takes dd.MM.yyyy or a year, and a half-typed day is not applied", () => {
    const { last, onChange } = open({ field: BOUGHT });
    fireEvent.change(screen.getByLabelText("au moins"), { target: { value: "1.3.2026" } });
    expect(last()).toMatchObject({ condition: "atLeast", value: "2026-03-01" });
    fireEvent.change(screen.getByLabelText("au plus"), { target: { value: "31.02." } });
    expect(last()).toMatchObject({ condition: "atLeast", value: "2026-03-01" });
    expect(onChange).toHaveBeenCalled();
    expect(screen.getByText(FR_FILTER_EDITOR_LABELS.dateHint)).toBeTruthy();
    expect(parseEditorDay("2026", true)).toBe("2026-12-31");
    expect(parseEditorDay("2026", false)).toBe("2026-01-01");
    expect(parseEditorDay("31.02.2026", false)).toBeNull();
  });

  it("a day typed into a bound clears when the filter is removed from outside", () => {
    const day: FilterPredicate = { id: "d", fieldId: "bought", type: "date", condition: "atLeast", value: "2026-03-01" };
    const { rerender, onChange, onClose } = open({ field: BOUGHT, predicate: day });
    const input = () => screen.getByLabelText("au moins") as HTMLInputElement;
    expect(input().value).toBe("01.03.2026");
    rerender(
      <MantineProvider theme={testTheme}>
        <FilterEditor field={BOUGHT} predicate={undefined} onChange={onChange} onClose={onClose} labels={FR_FILTER_EDITOR_LABELS} />
      </MantineProvider>
    );
    expect(input().value).toBe("");
    fireEvent.change(input(), { target: { value: "1.3." } });
    expect(input().value).toBe("1.3.");
  });

  it("«seulement les vides» in the column's own words is its own condition", async () => {
    const { last } = open({ field: BOUGHT });
    await userEvent.click(screen.getByLabelText("Seulement non achetés"));
    expect(last()).toMatchObject({ condition: "isEmpty" });
  });
});

describe("FilterEditor — a text and a yes/no", () => {
  it("a text is «contient», with «seulement les vides» where it can be empty", async () => {
    const { last } = open({ field: NOTE });
    fireEvent.change(screen.getByLabelText("Note contient"), { target: { value: "rayure" } });
    expect(last()).toMatchObject({ condition: "contains", value: "rayure" });
    fireEvent.change(screen.getByLabelText("Note contient"), { target: { value: "  " } });
    expect(last()).toBeNull();
    await userEvent.click(screen.getByLabelText("Seulement les vides"));
    expect(last()).toMatchObject({ condition: "isEmpty" });
    open({ field: VIN });
    expect(screen.getAllByLabelText("Seulement les vides")).toHaveLength(1);
  });

  it("a yes/no is one of Oui, Non, «(vide)»; the one chosen again is no filter", async () => {
    const { last } = open({ field: VAT });
    await userEvent.click(screen.getByLabelText("Non"));
    expect(last()).toMatchObject({ condition: "is", value: false });
    await userEvent.click(screen.getByLabelText("(vide)"));
    expect(last()).toMatchObject({ condition: "isEmpty" });
    const yes: FilterPredicate = { id: "v", fieldId: "vat", type: "boolean", condition: "is", value: true };
    const { last: last2 } = open({ field: VAT, predicate: yes });
    await userEvent.click(screen.getAllByLabelText("Oui").at(-1)!);
    expect(last2()).toBeNull();
  });
});

describe("FilterEditor — sort, foot, keys", () => {
  it("a column sorted by a rank reads «Aufsteigend» / «Absteigend», never «A bis Z» (Anto, 21.12.2026)", () => {
    open({ field: { ...STATUS, sortsByRank: true }, sort: { direction: null, onSort: () => {} } });
    expect(screen.getByRole("group", { name: "Trier" }).textContent).toBe("CroissantDécroissant");
  });

  it("sorts up and down in the column's words; removes the filter; hides the column", async () => {
    const onSort = vi.fn();
    const onHide = vi.fn();
    const set: FilterPredicate = { id: "s", fieldId: "status", type: "select", condition: "in", values: ["new"] };
    const { last } = open({ field: BOUGHT, predicate: { ...set, fieldId: "bought", type: "date", condition: "isEmpty", values: undefined }, sort: { direction: "desc", onSort }, onHide });
    const [up, down] = screen.getAllByRole("button", { name: /Plus/ });
    expect([up.textContent, down.textContent, down.getAttribute("aria-pressed")]).toEqual(["Plus ancien", "Plus récent", "true"]);
    await userEvent.click(up);
    expect(onSort).toHaveBeenCalledWith("asc");
    await userEvent.click(screen.getByRole("button", { name: "Retirer le filtre" }));
    expect(last()).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Masquer la colonne" }));
    expect(onHide).toHaveBeenCalled();
  });

  it("Escape closes; «‹ Tous les champs» goes back to the field list", async () => {
    const onBack = vi.fn();
    const { onClose } = open({ field: NOTE, onBack });
    fireEvent.keyDown(screen.getByLabelText("Note contient"), { key: "Escape" });
    expect(onClose).toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: "Tous les champs" }));
    expect(onBack).toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: "Fermer" }));
    expect(onClose).toHaveBeenCalledTimes(2);
  });
});

describe("FilterEditor — what it offers is what editorConditionsForField names (KAN-1204 PR 3e)", () => {
  // The SPA's guard (grid-filters-are-applied.test.ts) holds every served condition to one a screen
  // offers, through `editorConditionsForField`: here the editor itself is driven to each, so the two
  // cannot drift apart.
  type Step = (seen: () => FilterPredicate | null) => Promise<string | undefined> | string | undefined;
  const conditionsReached = async (field: FilterFieldDef, steps: Step[], values?: FilterEditorProps["values"]) => {
    const reached = new Set<string>();
    for (const step of steps) {
      cleanup();
      const seen = host({ field, values });
      const c = await step(seen);
      if (c) reached.add(c);
    }
    return [...reached].sort();
  };
  const tick = (label: string) => async (seen: () => FilterPredicate | null) => {
    await userEvent.click(screen.getByLabelText(label));
    return seen()?.condition;
  };
  const ticks = (a: string, b: string) => async (seen: () => FilterPredicate | null) => {
    await userEvent.click(screen.getByLabelText(a));
    await userEvent.click(screen.getByLabelText(b));
    return seen()?.condition;
  };
  const typeIn = (label: string, text: string) => (seen: () => FilterPredicate | null) => {
    fireEvent.change(screen.getByLabelText(label), { target: { value: text } });
    return seen()?.condition;
  };
  const both = (lo: string, hi: string) => (seen: () => FilterPredicate | null) => {
    fireEvent.change(screen.getByLabelText("au moins"), { target: { value: lo } });
    fireEvent.change(screen.getByLabelText("au plus"), { target: { value: hi } });
    return seen()?.condition;
  };
  const all = (type: FilterFieldDef["type"]): FilterFieldDef["conditions"] => ALL_CONDITIONS_BY_TYPE[type];

  it("a select: one value, a set, «(vide)»", async () => {
    const field = { ...STATUS, conditions: all("select") };
    expect(await conditionsReached(field, [tick("Neuf"), tick("(vide)")])).toEqual(editorConditionsForField(field).filter((c) => c !== "is").sort());
    const oneOnly = { ...STATUS, conditions: ["is", "isNot"] };
    expect(await conditionsReached(oneOnly, [tick("Neuf")])).toEqual(editorConditionsForField(oneOnly).sort());
  });

  it("a number and a date: each bound, both, «Nur leere»; a browser-filtered date's day bounds", async () => {
    for (const field of [{ ...KM, conditions: all("number") }, { ...BOUGHT, conditions: all("date") }]) {
      const [lo, hi] = field.type === "date" ? ["01.03.2026", "31.03.2026"] : ["10", "20"];
      const empty = field.emptyLabel ?? "Seulement les vides";
      const reached = await conditionsReached(field, [typeIn("au moins", lo), typeIn("au plus", hi), both(lo, hi), tick(empty)]);
      expect(reached, field.id).toEqual(editorConditionsForField(field).filter((c) => c !== "onOrAfter" && c !== "onOrBefore").sort());
    }
    const browserDate = { ...BOUGHT, conditions: ["onOrAfter", "onOrBefore", "isEmpty"] };
    expect(await conditionsReached(browserDate, [typeIn("au moins", "01.03.2026"), typeIn("au plus", "31.03.2026"), tick("Seulement non achetés")])).toEqual(
      editorConditionsForField(browserDate).sort()
    );
  });

  it("a text: «contient», «Nur leere»; with values to tick, a set and one value", async () => {
    const field = { ...NOTE, conditions: all("text") };
    expect(await conditionsReached(field, [typeIn("Note contient", "x"), tick("Seulement les vides")])).toEqual(editorConditionsForField(field).sort());
    const values = [{ value: "a", label: "Alpha" }, { value: "b", label: "Bêta" }];
    expect(await conditionsReached(field, [ticks("Alpha", "Bêta"), tick("(vide)")], values)).toEqual(["in", "isEmpty"]);
    const noSet = { ...NOTE, conditions: ["equals", "contains"] };
    expect(await conditionsReached(noSet, [tick("Alpha")], values)).toEqual(["equals"]);
    expect(editorConditionsForField(field, true)).toEqual(expect.arrayContaining(["in", "equals"]));
  });

  it("a yes/no: Oui / Non and «(vide)»", async () => {
    const field = { ...VAT, conditions: all("boolean") };
    expect(await conditionsReached(field, [tick("Oui"), tick("(vide)")])).toEqual(editorConditionsForField(field).sort());
  });
});
