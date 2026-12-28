/**
 * KAN-1718 (ADR-485) — the figure a pasted text stands for. A price list, a mail and a spreadsheet
 * each write amounts their own way, and react-number-format only drops what is no digit: «0,5» became
 * 5, «1.234,50» became 1.23. A text is read here when its notation allows one figure; «12,500» may be
 * twelve and a half or twelve thousand five hundred, so it is refused, never guessed.
 *
 * Read: digits, one decimal sign (`.` or `,`), one thousands sign (`'`, a space, or whichever of `.`
 * and `,` is not the decimal sign) with three digits in every group; the Swiss dash («12'500.–»); a
 * minus right before the figure; and the field's own `signs` («CHF», «%») on either side.
 * `pastedFigure.test.ts` lists the notations one by one.
 */
export type PastedFigure =
  /** «12500.5»: digits and at most one point, a «-» in front. */
  | { figure: string }
  | { refused: PasteRefusal };

export type PasteRefusal =
  /** One sign with exactly three digits after it: the decimal sign, or the thousands sign. */
  | { reason: "twoReadings"; text: string; asDecimal: number; asThousands: number }
  /** Another notation, another currency or unit, two figures, no figure. */
  | { reason: "noFigure" }
  /** The figure is clear, but the field takes none with decimals. */
  | { reason: "fraction" }
  /** The figure is clear, but finer than the field: «0.125» where an amount has two decimals. */
  | { reason: "tooFine"; most: number };

const NO_FIGURE: PastedFigure = { refused: { reason: "noFigure" } };

/** The digits of a whole figure, plain or grouped by one sign throughout; null for anything else. */
function wholeDigits(text: string): string | null {
  if (/^\d+$/.test(text)) return text;
  return /^[1-9]\d{0,2}([' .,])\d{3}(?:\1\d{3})*$/.test(text) ? text.replace(/\D/g, "") : null;
}

const escaped = (sign: string) => sign.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

/** Without the minus and the field's own signs: «- CHF 500» is a list item, «-CHF 500» an amount. */
function withoutSigns(text: string, signs: readonly string[]): { minus: boolean; body: string } | null {
  const own = signs.map((sign) => sign.trim()).filter(Boolean).sort((a, b) => b.length - a.length).map(escaped).join("|") || "(?!)";
  const parts = new RegExp(`^(-?)(?:(?:${own}) ?)?(-?)([\\d.,].*?)(?: ?(?:${own}))?$`, "i").exec(text);
  if (!parts || (parts[1] && parts[2])) return null;
  return { minus: Boolean(parts[1] || parts[2]), body: parts[3] };
}

export function readPastedFigure(pasted: string, signs: readonly string[] = []): PastedFigure {
  const text = pasted
    // Marks for the writing direction and the like, which spreadsheets copy along and nobody sees.
    .replace(/[\u200b\u200e\u200f\u202a-\u202e\u2060\ufeff]/g, "")
    .trim()
    .replace(/[\u00a0\u2007\u2009\u202f]/g, " ")
    .replace(/[\u2018\u2019\u02bc\u00b4`]/g, "'")
    .replace(/^[\u2212\u2013]/, "-");
  const parts = withoutSigns(text, signs);
  if (!parts) return NO_FIGURE;
  const sign = parts.minus ? "-" : "";

  // «12'500.–»: the dash stands for the Rappen, so the sign before it is the decimal sign.
  const francs = /^(.*\d)[.,](?:--?|[\u2013\u2014])$/.exec(parts.body);
  // «12'500.» at the end of a sentence says no more than «12'500».
  const body = francs ? francs[1] : parts.body.replace(/[.,]$/, "");
  const whole = wholeDigits(body);
  if (francs) return whole === null ? NO_FIGURE : { figure: sign + whole };

  const at = Math.max(body.lastIndexOf("."), body.lastIndexOf(","));
  if (at < 0 || body.indexOf(body[at]) < at) return whole === null ? NO_FIGURE : { figure: sign + whole };

  const [before, after] = [body.slice(0, at), body.slice(at + 1)];
  const francsPart = before === "" ? "0" : wholeDigits(before);
  if (francsPart === null || !/^\d+$/.test(after)) return NO_FIGURE;
  // `whole` reads the same text with this one sign between thousands.
  if (whole !== null) {
    return { refused: { reason: "twoReadings", text: sign + body, asDecimal: Number(`${sign}${before}.${after}`), asThousands: Number(sign + whole) } };
  }
  return { figure: `${sign}${francsPart}.${after}` };
}
