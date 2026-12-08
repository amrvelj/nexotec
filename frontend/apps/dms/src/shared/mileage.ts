// KAN-950 — what a typed mileage is. Anto's ruling (2026-12-03): a mileage is a whole number of
// kilometres from 0; a minus sign or a decimal is refused where it is typed, never stripped. One
// reading of the text for every screen that takes a mileage (`MileageField`).

/** An odometer shows at most seven digits — the server's bound too
 * (`app/aftersales/services/stays.py::MAX_MILEAGE`). */
export const MAX_MILEAGE_KM = 9_999_999

export type ParsedMileage =
  | { kind: 'empty' }
  /** A minus sign, a decimal, a letter: not a whole number of kilometres from 0. */
  | { kind: 'invalid' }
  | { kind: 'tooHigh' }
  | { kind: 'km'; km: number }

/**
 * The typed text as kilometres. Swiss thousands separators (`'`, `’`) and spaces are allowed and
 * a trailing «km» is ignored; anything else that is not a digit — a «-», a «.» or «,» — makes it
 * invalid. Never strips a character to make the text fit.
 */
export function parseMileage(text: string): ParsedMileage {
  const trimmed = text.trim()
  if (trimmed === '') return { kind: 'empty' }
  const compact = trimmed
    .replace(/\s*km$/i, '')
    .replace(/['’\s  ]/g, '')
  if (!/^\d+$/.test(compact)) return { kind: 'invalid' }
  const km = Number(compact)
  if (km > MAX_MILEAGE_KM) return { kind: 'tooHigh' }
  return { kind: 'km', km }
}

/** The kilometres, or null for an empty, refused or too high text. */
export function mileageKm(text: string): number | null {
  const parsed = parseMileage(text)
  return parsed.kind === 'km' ? parsed.km : null
}

/** True when `km` lies below the car's last known reading — allowed once confirmed. */
export function isBelowLastKnown(km: number | null, lastKnown: number | null | undefined): boolean {
  return km !== null && lastKnown != null && km < lastKnown
}

/** Thrown by an inline save given a refused mileage text — `MileageInlineEditor` holds it back first. */
export class MileageRefused extends Error {
  constructor() {
    super('mileage refused')
    this.name = 'MileageRefused'
  }
}

/** The car's current reading as the server reckons it (FR-V-07, `vehicle_history.current_mileage`):
 * the latest by reading date, ties to the later record — the one a new reading is checked against. */
export function lastKnownReading(readings: readonly { id: string; value: number; readingDate: string }[]): number | null {
  let latest: { id: string; value: number; readingDate: string } | null = null
  for (const r of readings) {
    if (latest === null || r.readingDate > latest.readingDate || (r.readingDate === latest.readingDate && r.id > latest.id)) latest = r
  }
  return latest?.value ?? null
}
