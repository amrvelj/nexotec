import { describe, expect, it } from "vitest";
import { formatCurrencyChf, formatNumber, formatSignedCurrencyChf } from "./swissNumber";

// KAN-160: the kit holds the one implementation, so the kit's own suite pins
// it — apps/dms's format.test.ts covers the same functions through the
// re-export, including the KAN-156 newer-CLDR emulation.

describe("formatNumber", () => {
  it("groups with the ASCII apostrophe and uses a period decimal", () => {
    expect(formatNumber(12500)).toBe("12'500");
    expect(formatNumber(1250000)).toBe("1'250'000");
    expect(formatNumber(1234.5)).toBe("1'234.5");
    expect(formatNumber(999)).toBe("999");
  });

  // KAN-164: without fractionDigits Intl caps at 3 decimals; a DECIMAL(12, 4)
  // value needs all four kept, and trailing zeros shown at the column's scale.
  it("keeps exactly the fraction digits asked for", () => {
    expect(formatNumber(1234.5678)).toBe("1'234.568");
    expect(formatNumber(1234.5678, 4)).toBe("1'234.5678");
    expect(formatNumber(1234.5, 4)).toBe("1'234.5000");
    expect(formatNumber(0, 4)).toBe("0.0000");
    expect(formatNumber(12500, 0)).toBe("12'500");
  });
});

describe("formatCurrencyChf", () => {
  it("prints CHF, two decimals and a real minus sign", () => {
    expect(formatCurrencyChf(12500)).toBe("CHF 12'500.00");
    expect(formatCurrencyChf(23450.5)).toBe("CHF 23'450.50");
    expect(formatCurrencyChf(-1500)).toBe("− CHF 1'500.00");
  });
});

// KAN-1049 (ADR-076): half-up to the Rappen, from the decimal digits — the same
// text app.core.i18n.format_currency_chf prints for the same amount
// (tests/core/test_i18n_formatting.py pins the identical cases).
describe("formatCurrencyChf rounds half-up to the Rappen, as the backend", () => {
  const cases: [number | string, string][] = [
    [0.145, "CHF 0.15"],
    [0.425, "CHF 0.43"],
    [1.005, "CHF 1.01"],
    [999.995, "CHF 1'000.00"],
    ["0.1450", "CHF 0.15"],
    ["0.4250", "CHF 0.43"],
    ["1.0050", "CHF 1.01"],
    ["999.9950", "CHF 1'000.00"],
    [-1.005, "− CHF 1.01"],
    ["-0.4250", "− CHF 0.43"],
    [1.0049, "CHF 1.00"],
    [-0.004, "CHF 0.00"],
    [0, "CHF 0.00"],
    [1e-7, "CHF 0.00"],
    [1234567.125, "CHF 1'234'567.13"],
  ];
  it.each(cases)("%s → %s", (value, text) => {
    expect(formatCurrencyChf(value)).toBe(text);
  });

  // The ticket counted 4,588 of the 100,000 x.xx50 below CHF 1000 rounding down; the
  // sweep covers the francs where the old code failed most densely (0–20) and the top (990–999).
  it("rounds every x.xx50 up, as a number and as the API's decimal string", () => {
    const wrong: string[] = [];
    const francsSwept = [...Array.from({ length: 21 }, (_, i) => i), ...Array.from({ length: 10 }, (_, i) => 990 + i)];
    for (const francs of francsSwept) {
      for (let rappen = 0; rappen < 100; rappen += 1) {
        const text = `${francs}.${String(rappen).padStart(2, "0")}50`;
        const up = francs * 100 + rappen + 1;
        const expected = `CHF ${formatNumber(Math.floor(up / 100))}.${String(up % 100).padStart(2, "0")}`;
        if (formatCurrencyChf(Number(text)) !== expected || formatCurrencyChf(text) !== expected) wrong.push(text);
      }
    }
    expect(wrong).toEqual([]);
  });

  it("shows a non-finite value as before, never throwing in a render", () => {
    expect(formatCurrencyChf(Number.NaN)).toBe("CHF NaN");
    // A string that is no decimal never reads as an amount (review of KAN-1049).
    expect(formatCurrencyChf("")).toBe("CHF NaN");
    expect(formatCurrencyChf("0x10")).toBe("CHF NaN");
  });
});


// KAN-949: the Wagenbuch wrote «− CHF 21'000.00» in its result and «−CHF 21'000.00» in the row —
// a sign glued onto the absolute amount. A change reads with its sign spaced as a negative amount.
describe("formatSignedCurrencyChf", () => {
  it("writes a negative change exactly as formatCurrencyChf writes the negative amount", () => {
    expect(formatSignedCurrencyChf(-21000)).toBe("− CHF 21'000.00");
    expect(formatSignedCurrencyChf(-21000)).toBe(formatCurrencyChf(-21000));
    expect(formatSignedCurrencyChf("-1500.00")).toBe("− CHF 1'500.00");
  });

  it("puts a spaced plus before a positive change and no sign before none", () => {
    expect(formatSignedCurrencyChf(800)).toBe("+ CHF 800.00");
    expect(formatSignedCurrencyChf("24500.00")).toBe("+ CHF 24'500.00");
    expect(formatSignedCurrencyChf(0)).toBe("CHF 0.00");
    expect(formatSignedCurrencyChf(-0.004)).toBe("CHF 0.00");
    expect(formatSignedCurrencyChf(Number.NaN)).toBe("CHF NaN");
  });
});
