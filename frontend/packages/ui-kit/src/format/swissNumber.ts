// The frontend mirror of app.core.i18n's format_number_ch/
// format_currency_chf — "identical across all four languages, takes no
// language parameter at all" (that module's own docstring), so there is
// deliberately no `locale` parameter here. It matters more than it sounds:
// Intl.NumberFormat's own fr-CH data uses a COMMA decimal separator
// (verified — `1'234,5` under fr-CH vs `1'234.5` under de-CH/it-CH/en-CH),
// which would silently diverge from every PDF WeasyPrint renders (always a
// period) if this forwarded the active UI language instead of pinning to
// 'de-CH'. The grouping separator is pinned too (KAN-156): it is not taken
// from Intl's output, because CLDR's own de-CH data changed it — older ICU
// builds give the ASCII apostrophe (U+0027), newer ones (ICU 77 / CLDR 46+,
// and the browsers that ship them) the typographic U+2019. The PDFs always
// print U+0027, so formatSwiss rebuilds the string from formatToParts and
// writes every group and decimal part itself; only the digits come from Intl.
//
// It lives in the kit, not in apps/dms (KAN-160), because the kit's own
// DataGrid footer total needs it and the kit cannot import from an app.
// apps/dms/src/shared/format.ts re-exports both functions; this file is the
// one implementation, and the only place allowed to call Intl.NumberFormat
// (frontend/apps/dms/src/architecture/no-locale-number-format.test.ts).

const GROUP = "'";
const DECIMAL = ".";

function formatSwiss(value: number | bigint, options?: Intl.NumberFormatOptions): string {
  return new Intl.NumberFormat("de-CH", options)
    .formatToParts(value)
    .map((part) => (part.type === "group" ? GROUP : part.type === "decimal" ? DECIMAL : part.value))
    .join("");
}

// `fractionDigits` fixes the decimals shown (KAN-164). format_number_ch
// prints a Decimal at its own scale (`Decimal("1234.5000")` → `1'234.5000`);
// a JS number carries no scale, so a caller rendering a DECIMAL column states
// the column's scale here. Without it Intl rounds to at most 3 decimals,
// which would silently drop the fourth of a DECIMAL(12, 4).
export function formatNumber(value: number, fractionDigits?: number): string {
  if (fractionDigits === undefined) return formatSwiss(value);
  return formatSwiss(value, { minimumFractionDigits: fractionDigits, maximumFractionDigits: fractionDigits });
}

// KAN-1049 (ADR-076): a CHF amount is shown rounded half-up to the Rappen —
// half away from zero, as the backend's format_currency_chf (ROUND_HALF_UP)
// and ADR-215's money calculation. The rounding works on the amount's decimal
// digits, never on `value * 100` in binary floating point: 1.005 is stored as
// 1.00499999999999989…, so Math.round(1.005 * 100) gave 100 and «CHF 1.00».
// A number is read through its shortest round-trip text (String(1.005) is
// "1.005", the decimal the API sent); a decimal string from the API is taken
// as it is.
const DECIMAL_TEXT = /^([+-]?)(\d*)(?:\.(\d*))?(?:e([+-]?\d+))?$/i;

function roundHalfUpToRappen(value: number | string): { negative: boolean; francs: string; rappen: string } | null {
  const text = typeof value === "number" ? String(value) : value.trim();
  const match = DECIMAL_TEXT.exec(text);
  if (match === null || (match[2] === "" && (match[3] ?? "") === "")) return null; // NaN, Infinity, not a number
  const [, signText, intText, fracText = "", expText] = match;
  // The digits without a point, and where the point stands among them.
  const digits = `${intText}${fracText}`;
  const point = intText.length + Number(expText ?? 0);
  const padded = point < 0 ? `${"0".repeat(-point)}${digits}` : digits;
  const at = Math.max(point, 0);
  const whole = padded.slice(0, at).padEnd(at, "0");
  const fraction = padded.slice(at);
  let cents = BigInt(`${whole}${fraction.slice(0, 2).padEnd(2, "0")}` || "0");
  if ((fraction[2] ?? "0") >= "5") cents += 1n; // half-up: the third decimal decides, away from zero
  const centsText = cents.toString().padStart(3, "0");
  return {
    negative: signText === "-" && cents !== 0n,
    francs: centsText.slice(0, -2),
    rappen: centsText.slice(-2),
  };
}

export function formatCurrencyChf(value: number | string): string {
  const rounded = roundHalfUpToRappen(value);
  if (rounded === null) {
    // Not a finite decimal amount: a non-finite number shows as Intl shows it («CHF NaN»), as before
    // KAN-1049, and a string that is no decimal («», «0x10») as NaN too — never as a real amount
    // (the backend's Decimal refuses it), never a throw in a render.
    const shown = typeof value === "number" ? value : Number.NaN;
    return `CHF ${formatSwiss(shown, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
  }
  const { negative, francs, rappen } = rounded;
  const sign = negative ? "− " : ""; // real minus sign U+2212, matching format_currency_chf
  return `${sign}CHF ${formatSwiss(BigInt(francs))}${DECIMAL}${rappen}`;
}

// KAN-949: a change to an amount (a Wagenbuch entry's effect on the result, a valuation's
// delta) reads with its sign in front, spaced as formatCurrencyChf spaces a negative amount:
// «+ CHF 800.00», «− CHF 1'500.00» (the real minus sign, U+2212), «CHF 0.00» for no change. One
// spelling, so a negative row and the negative total beside it read the same — never a sign
// glued onto formatCurrencyChf(Math.abs(…)), which wrote «−CHF 21'000.00».
export function formatSignedCurrencyChf(value: number | string): string {
  const rounded = roundHalfUpToRappen(value);
  const shown = formatCurrencyChf(value);
  if (rounded === null || rounded.negative || /^0*$/.test(`${rounded.francs}${rounded.rappen}`)) return shown;
  return `+ ${shown}`;
}
