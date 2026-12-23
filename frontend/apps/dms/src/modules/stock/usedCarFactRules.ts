// KAN-1263: what the server takes for the facts a used car is sold with, said on screen before
// anything is sent — one set of rules for the car page (`useUsedCarFacts`) and the take-in's
// second step (`StockIntakeFactsStep`). Mirrors of `app/inventory/schemas/stock_item.py`, never
// rules of their own: the server still decides.
import { todayLocalIsoDate } from '../../utils/format'

/** The server's bounds. */
export const MAX_PREVIOUS_OWNERS = 99
export const MAX_INTERNAL_NOTE_LENGTH = 1000

/** «Letzte MFK» is recorded once it has happened: a day after today (where the user sits) is refused. */
export function isFutureMfkDate(isoDate: string): boolean {
  return isoDate !== '' && isoDate > todayLocalIsoDate()
}

/** «Vorbesitzer» as typed: the count, null for an empty field, or `'invalid'` — digits only,
 * 0–99; the text stays as typed, never stripped. */
export function previousOwnerCountOf(typed: string): number | null | 'invalid' {
  const text = typed.trim()
  if (!text) return null
  return /^\d{1,2}$/.test(text) ? Number(text) : 'invalid'
}
