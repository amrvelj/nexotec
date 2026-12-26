// KAN-1265 PR 4, KAN-1327 (Anto, 24.12.2026): how the car page shows the cost basis and
// the margin the server computes (the stock read's `costBasis`, `margin`, `marginPercent`, and the
// price card's preview `GET …/margin`). The screen never computes either: it formats them.
import { formatCurrencyChf, formatNumber } from '../../../../utils/format'
import { useReadsWithPrices } from '../../../../auth/useReadsWithPrices'
import { purchaseBooked } from '../stockRowMenu'
import type { StockItemRead } from '../../../../api/types'

/** The margin's figures as the server sends them (decimal strings; null while not known or withheld). */
export interface MarginFigures {
  costBasis?: string | null
  margin?: string | null
  marginPercent?: string | null
}

// The modules the margin and its cost basis belong to: `MARGIN_FIGURE` in `app/core/permissions.py`
// (Bestand and Verkauf). Withheld only when both are read «ohne Preise» (KAN-872 Q2).
const MARGIN_FIGURE_MODULES = ['stock', 'sales'] as const

/**
 * Whether the reader is shown the margin's figures at all — whether their rows are drawn, never
 * the figures themselves (the server withholds them, ADR-370). A reader of Bestand and Verkauf both
 * «ohne Preise» (the session's `readableModules`) sees no row, on a car bought or not; and a bought
 * car (told by its purchase date) whose cost basis still arrives withheld — the setting changed
 * since the session was read — draws none either, never «offen» for a figure that exists. The one
 * bought car whose cost basis is truly not known is a VAT-charging supplier's while the Betrieb has
 * no VAT rate (KAN-1327): its purchase price arrives, its cost basis does not, and the rows say «offen». A reader of
 * Bestand «ohne Preise» gets no purchase price, cannot be told the two apart, and sees no row there.
 */
export function useMarginFiguresShown(
  item: Pick<StockItemRead, 'purchaseDate' | 'purchasePrice' | 'costBasis' | 'supplierIsVatRegistered'>,
): boolean {
  const readsWithPrices = useReadsWithPrices(...MARGIN_FIGURE_MODULES)
  const vatRateMissing = item.purchasePrice != null && item.supplierIsVatRegistered === true
  return readsWithPrices && (!purchaseBooked(item) || item.costBasis != null || vatRateMissing)
}

/** «20.0», «−8.1»: one decimal, the Swiss separator of every UI language (ADR-076), a real minus sign. */
export function formatMarginPercent(percent: string): string {
  const value = Number(percent)
  return `${value < 0 ? '−' : ''}${formatNumber(Math.abs(value), 1)}`
}

/** The amount and percent a margin text interpolates, or null while the margin is not known. */
export function marginParts(figures: MarginFigures): { amount: string; percent: string } | null {
  if (figures.margin == null || figures.marginPercent == null) return null
  return { amount: formatCurrencyChf(figures.margin), percent: formatMarginPercent(figures.marginPercent) }
}

/** A margin below zero: the sale loses money. */
export function isLoss(figures: MarginFigures): boolean {
  return figures.margin != null && Number(figures.margin) < 0
}
