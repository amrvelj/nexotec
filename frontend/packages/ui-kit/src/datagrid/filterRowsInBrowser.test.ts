import { describe, expect, it } from "vitest";
import { type FilterPredicate, filterRowsInBrowser } from "./filterPredicate";

interface Row {
  name: string;
  account: string | null;
  days: number | null;
  kind: string | null;
}

const ROWS: Row[] = [
  { name: "Müller AG", account: "K-100", days: 30, kind: "oem" },
  { name: "Autoteile Zürich", account: null, days: 14, kind: null },
  { name: "Bremsen Bern", account: "k-200", days: null, kind: "aftermarket" },
];

const valueOf = (row: Row, fieldId: string) => row[fieldId as keyof Row];

function names(predicates: FilterPredicate[]): string[] {
  return filterRowsInBrowser(ROWS, predicates, valueOf, "de-CH").map((row) => row.name);
}

const p = (fieldId: string, type: FilterPredicate["type"], condition: string, value?: string | number, valueTo?: number): FilterPredicate => ({
  id: `${fieldId}:${condition}`,
  fieldId,
  type,
  condition,
  value,
  valueTo,
});

describe("filterRowsInBrowser (KAN-1070)", () => {
  it("keeps every row without a predicate", () => {
    expect(names([])).toEqual(["Müller AG", "Autoteile Zürich", "Bremsen Bern"]);
  });

  it("text: contains ignores case; equals ignores case and accents; notEquals keeps a row without a value", () => {
    expect(names([p("name", "text", "contains", "zÜRICH")])).toEqual(["Autoteile Zürich"]);
    expect(names([p("name", "text", "equals", "muller ag")])).toEqual(["Müller AG"]);
    expect(names([p("account", "text", "equals", "K-200")])).toEqual(["Bremsen Bern"]);
    expect(names([p("account", "text", "notEquals", "K-100")])).toEqual(["Autoteile Zürich", "Bremsen Bern"]);
    expect(names([p("account", "text", "contains", "k")])).toEqual(["Müller AG", "Bremsen Bern"]);
  });

  it("number: every comparison, a row without a value fails each", () => {
    expect(names([p("days", "number", "equals", 14)])).toEqual(["Autoteile Zürich"]);
    expect(names([p("days", "number", "atLeast", 14)])).toEqual(["Müller AG", "Autoteile Zürich"]);
    expect(names([p("days", "number", "atMost", 14)])).toEqual(["Autoteile Zürich"]);
    expect(names([p("days", "number", "greaterThan", 14)])).toEqual(["Müller AG"]);
    expect(names([p("days", "number", "lessThan", 30)])).toEqual(["Autoteile Zürich"]);
    expect(names([p("days", "number", "between", 10, 20)])).toEqual(["Autoteile Zürich"]);
  });

  it("select: is, and isNot keeps a row without a value", () => {
    expect(names([p("kind", "select", "is", "oem")])).toEqual(["Müller AG"]);
    expect(names([p("kind", "select", "isNot", "oem")])).toEqual(["Autoteile Zürich", "Bremsen Bern"]);
  });

  it("predicates on two fields must both hold", () => {
    expect(names([p("account", "text", "contains", "k"), p("days", "number", "atLeast", 20)])).toEqual(["Müller AG"]);
  });

  it("refuses a date condition instead of filtering quietly wrong", () => {
    expect(() => names([{ id: "d", fieldId: "name", type: "date", condition: "today" }])).toThrow(/cannot apply date:today/);
  });
});
