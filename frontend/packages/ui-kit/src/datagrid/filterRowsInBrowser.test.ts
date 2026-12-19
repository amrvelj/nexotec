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

  it("refuses any other date condition instead of filtering quietly wrong", () => {
    for (const condition of ["today", "thisWeek", "thisMonth", "thisYear", "inTheLastDays", "moreThanDaysAgo", "on", "before", "after"]) {
      expect(() => names([{ id: "d", fieldId: "name", type: "date", condition, value: "2026-03-12", days: 7 }])).toThrow(
        new RegExp(`cannot apply date:${condition}`),
      );
    }
  });
});

// KAN-1106: «ab» / «bis» a calendar day, inclusive. The grid hands the day its cell shows.
describe("filterRowsInBrowser — date bounds (KAN-1106)", () => {
  interface Dated {
    id: string;
    day: string | null;
  }
  const DATED: Dated[] = [
    { id: "march-11", day: "2026-03-11" },
    { id: "march-12", day: "2026-03-12" },
    { id: "july-02", day: "2026-07-02" },
    { id: "none", day: null },
    { id: "empty", day: "" },
  ];
  const ids = (predicate: FilterPredicate, rows: Dated[] = DATED) =>
    filterRowsInBrowser(rows, [predicate], (row, fieldId) => row[fieldId as keyof Dated], "de-CH").map((row) => row.id);
  const bound = (condition: string, value: string): FilterPredicate => ({ id: condition, fieldId: "day", type: "date", condition, value });

  it("onOrAfter keeps the bound's own day and later", () => {
    expect(ids(bound("onOrAfter", "2026-03-12"))).toEqual(["march-12", "july-02"]);
  });

  it("onOrBefore keeps the bound's own day and earlier", () => {
    expect(ids(bound("onOrBefore", "2026-03-12"))).toEqual(["march-11", "march-12"]);
  });

  it("a row without a date, or a bound that is no day, matches neither", () => {
    expect(ids(bound("onOrAfter", "2000-01-01"))).toEqual(["march-11", "march-12", "july-02"]);
    expect(ids(bound("onOrBefore", "2100-01-01"))).toEqual(["march-11", "march-12", "july-02"]);
    expect(ids(bound("onOrAfter", "12.03.2026"))).toEqual([]);
  });

  it("refuses a value that is no calendar day (an instant), never comparing it quietly wrong", () => {
    expect(() => ids(bound("onOrAfter", "2026-03-12"), [{ id: "instant", day: "2026-03-11T23:30:00Z" }])).toThrow(/compares calendar days/);
  });
});
