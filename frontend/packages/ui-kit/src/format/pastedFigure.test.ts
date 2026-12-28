import { describe, expect, it } from "vitest";
import { readPastedFigure, type PastedFigure } from "./pastedFigure";

// KAN-1718 — every notation an amount is pasted in, and what it is read as. A figure read wrongly is a
// wrong price, so each one is decided here; one that allows two figures is refused, never guessed.

const CHF = ["CHF", "Fr.", "Fr", "SFr.", "SFr"];
const read = (text: string, signs: readonly string[] = CHF) => readPastedFigure(text, signs);
const reason = (read: PastedFigure) => ("refused" in read ? read.refused.reason : read.figure);

describe("a pasted figure is read (KAN-1718)", () => {
  it.each([
    // As the app and the Swiss write it.
    ["12500", "12500"],
    ["1'234.50", "1234.50"],
    ["1’234.50", "1234.50"],
    ["1`234.50", "1234.50"],
    ["1´234.50", "1234.50"],
    ["12'500", "12500"],
    ["1'234'567.05", "1234567.05"],
    ["1'234,50", "1234.50"],
    ["12'500.500", "12500.500"], // the apostrophe groups, so the point is the decimal sign
    ["0.5", "0.5"],
    ["0.50", "0.50"],
    // A decimal comma.
    ["0,5", "0.5"],
    ["12,5", "12.5"],
    ["12,50", "12.50"],
    ["1234,5", "1234.5"],
    ["1234,500", "1234.500"], // four digits before it: no thousands sign stands there
    ["0,125", "0.125"], // no thousand begins with 0
    ["0.125", "0.125"],
    ["12,5000", "12.5000"],
    [",5", "0.5"],
    [".5", "0.5"],
    // Spaces between the thousands: plain, no-break, thin, narrow no-break.
    ["1 234,50", "1234.50"],
    ["1\u00a0234,50", "1234.50"],
    ["1\u2009234.50", "1234.50"],
    ["1\u202f234\u202f567,89", "1234567.89"],
    ["12 500", "12500"],
    // Point and comma together: the last one is the decimal sign.
    ["1.234,50", "1234.50"],
    ["1,234.50", "1234.50"],
    ["12.345.678,90", "12345678.90"],
    ["12,345,678.90", "12345678.90"],
    ["1.234,567", "1234.567"],
    ["1,234.567", "1234.567"],
    // The same sign more than once can only group.
    ["1.234.567", "1234567"],
    ["1,234,567", "1234567"],
    // The Swiss dash for no Rappen.
    ["12'500.–", "12500"],
    ["12’500.–", "12500"],
    ["12'500.-", "12500"],
    ["12'500.--", "12500"],
    ["12'500.—", "12500"],
    ["12'500,-", "12500"],
    ["12500.–", "12500"],
    ["12.500,-", "12500"],
    ["12,500.–", "12500"],
    ["12.500.–", "12500"], // the dash ends the amount: nothing before it is a decimal
    // With the currency, on either side.
    ["CHF 12'500.00", "12500.00"],
    ["CHF12'500.00", "12500.00"],
    ["chf 12500", "12500"],
    ["CHF\u00a012’500.–", "12500"],
    ["Fr. 12'500.–", "12500"],
    ["SFr. 1'234.50", "1234.50"],
    ["12'500.00 CHF", "12500.00"],
    ["12'500.– Fr.", "12500"],
    // Below zero: the hyphen, the minus sign, the dash a word processor makes of it.
    ["-500", "-500"],
    ["\u2212500.50", "-500.50"],
    ["–500", "-500"],
    ["-CHF 500", "-500"],
    ["CHF -500", "-500"],
    ["CHF -12'500.–", "-12500"],
    // What copying takes along.
    ["  12'500.00 \r\n", "12500.00"],
    ["\u202d12'500.00\u202c", "12500.00"],
    ["12'500.", "12500"],
    ["12'500,", "12500"],
    ["1.234,50.", "1234.50"],
  ])("«%s» is %s", (text, figure) => {
    expect(read(text)).toEqual({ figure });
  });
});

describe("a pasted text that allows two figures is refused, with both named (KAN-1718)", () => {
  it.each([
    ["12,500", 12.5, 12500],
    ["1,234", 1.234, 1234],
    ["100,000", 100, 100000],
    // A German mail writes twelve thousand five hundred like this, a spreadsheet twelve and a half.
    ["12.500", 12.5, 12500],
    ["1.234", 1.234, 1234],
    ["-12,500", -12.5, -12500],
  ])("«%s» is %d or %d", (text, asDecimal, asThousands) => {
    expect(read(text)).toEqual({ refused: { reason: "twoReadings", text, asDecimal, asThousands } });
  });

  it("the currency and the end of a sentence do not decide it", () => {
    for (const text of ["CHF 12,500", "12,500 CHF", "12,500.", "12.500,"]) expect(reason(read(text))).toBe("twoReadings");
  });
});

describe("a pasted text that is no single figure is refused (KAN-1718)", () => {
  it.each([
    "",
    " ",
    "abc",
    "-",
    ".",
    ".–",
    "CHF",
    // Groups that are none.
    "1'23",
    "1'2345",
    "12 50",
    "0'500",
    "1,00,000",
    "1,234,56",
    "12.345.6",
    "1.234 567",
    "1'234 567",
    "1'234.567.890",
    "1.234,567.89",
    "31.12.2026",
    // Two figures, or a figure in a sentence.
    "12\t13",
    "100\n200",
    "100 - 200",
    "2 x 500",
    "Total 12'500",
    "12'500 inkl. MWST",
    // A letter that changes the figure.
    "12.5k",
    "1.2 Mio.",
    "1e3",
    // Another currency or unit than the field's.
    "EUR 500",
    "€ 500",
    "500 $",
    "5 %",
    // A minus that may be a dash, twice, or behind the figure; brackets for «below zero».
    "- 500",
    "--500",
    "-CHF -500",
    "500-",
    "(500)",
    "+500",
  ])("«%s»", (text) => {
    expect(reason(read(text))).toBe("noFigure");
  });
});

describe("the field's own signs (KAN-1718)", () => {
  it("a percentage takes «%», in a field that shows it", () => {
    expect(read("8,1 %", [" %"])).toEqual({ figure: "8.1" });
    expect(read("8.1%", [" %"])).toEqual({ figure: "8.1" });
    expect(reason(read("8.1 %", []))).toBe("noFigure");
  });

  it("a sign is a text, never a pattern", () => {
    expect(read("15 Std.", [" Std."])).toEqual({ figure: "15" });
    expect(reason(read("15 Stdx", [" Std."]))).toBe("noFigure");
  });
});
