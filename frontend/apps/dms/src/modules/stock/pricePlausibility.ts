// KAN-920 (Anto, 2026-12-03, Q1): a price far from what the car is worth is
// questioned, never refused — the screen asks the dealer to confirm it and the
// dealer can always save. The server refuses only a price at or below zero
// (422 `price_not_positive`); this rule lives only here, on screen.
//
// Implausible = more than 3× or less than ⅓ of the car's reference price —
// the first of the caller's candidates that holds one: the Details tab names its
// list price and purchase price; the car page's price in place (KAN-1265) its
// cost basis first (PR 4, the server's), then those two and its valuation
// reference; with none, below CHF 500 or above CHF 1'000'000.

export const PLAUSIBLE_FACTOR = 3
export const PLAUSIBLE_FLOOR_CHF = 500
export const PLAUSIBLE_CEILING_CHF = 1_000_000

// `valuation`: the stock item's valuation reference; `costBasis`: the car's cost basis
// (ADR-254, the stock read's) — both the car page's price in place (KAN-1265).
export type PriceReferenceKind = 'costBasis' | 'listPrice' | 'purchasePrice' | 'valuation'

export interface PriceReference {
  kind: PriceReferenceKind
  amount: number
}

type Amount = string | number | null | undefined

function positive(value: Amount): number | null {
  if (value == null || value === '') return null
  const n = Number(value)
  return Number.isFinite(n) && n > 0 ? n : null
}

/** The first of `candidates` that holds a price above zero, or null. */
export function priceReference(candidates: Array<[PriceReferenceKind, Amount]>): PriceReference | null {
  for (const [kind, value] of candidates) {
    const amount = positive(value)
    if (amount != null) return { kind, amount }
  }
  return null
}

export type PlausibilityVerdict =
  | { plausible: true }
  | { plausible: false; reference: PriceReference | null }

/** Whether `price` (above zero — the caller refuses the rest) needs the dealer's confirmation. */
export function judgePrice(price: number, reference: PriceReference | null): PlausibilityVerdict {
  if (reference == null) {
    return price < PLAUSIBLE_FLOOR_CHF || price > PLAUSIBLE_CEILING_CHF ? { plausible: false, reference: null } : { plausible: true }
  }
  const tooHigh = price > reference.amount * PLAUSIBLE_FACTOR
  const tooLow = price < reference.amount / PLAUSIBLE_FACTOR
  return tooHigh || tooLow ? { plausible: false, reference } : { plausible: true }
}
