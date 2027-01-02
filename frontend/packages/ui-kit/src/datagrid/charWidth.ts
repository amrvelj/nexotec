import { HEADER_PADDING_X } from "./DataGridHeader";

// A column's width from what it holds: a number of characters, not a number of pixels (KAN-1178, KAN-1651).

/** A body cell's font size, and the advance of one character of the
 * monospace stack at that size (0.6 em in SF Mono, Menlo and DejaVu Sans
 * Mono; 0.61 leaves a pixel of slack). */
export const CELL_FONT_SIZE = 14;
const MONO_CHAR_EM = 0.61;
/** A proportional font's widest digit or capital is about as wide (VINs and
 * numbers are the identifiers `fitChars` is for). */
const SANS_CHAR_EM = 0.62;
/** A badge's own type (11 px, half bold: a word's letters take up to 0.58 em on average, in Arial and in Inter), and its pill: padding, border, dot and gap. */
const BADGE_FONT_SIZE = 11;
const BADGE_CHAR_EM = 0.58;
const BADGE_PILL_ROOM = 27;

/** The width of a column whose cells hold up to `chars` characters, the cell's side padding included.
 * `meta.fitChars` sizes an unsized column by it; a column with a `width` of its own (one that takes no
 * share of the spare width) names it as that: `width: columnWidthForChars(DATE_LENGTH)`. */
export function columnWidthForChars(chars: number, { mono = false }: { mono?: boolean } = {}): number {
  return Math.ceil(chars * CELL_FONT_SIZE * (mono ? MONO_CHAR_EM : SANS_CHAR_EM)) + HEADER_PADDING_X;
}

/** The width of a column whose cells hold one badge, from every text the badge can carry in the UI language (KAN-1651,
 * KAN-1833): a badge never wraps, and the longest text is as good as the shortest. */
export function columnWidthForBadge(labels: string[]): number {
  return Math.ceil(Math.max(...labels.map((label) => label.length)) * BADGE_FONT_SIZE * BADGE_CHAR_EM) + BADGE_PILL_ROOM + HEADER_PADDING_X;
}
