// KAN-1265 PR 4 (ADR-254, ADR-291; Anto, 22.12.2026): how the car page shows the cost basis and
// the margin the server computes (the stock read's `costBasis`, `margin`, `marginPercent`, and the
// price card's preview `GET …/margin`). The screen never computes either: it formats them.
import { formatCurrencyChf, formatNumber } from '../../../../utils/format'
import { purchaseBooked } from '../stockRowMenu'
import type { StockItemRead } from '../../../../api/types'

/** The margin's figures as the server sends them (decimal strings; null while not known or withheld). */
export interface MarginFigures {
  costBasis?: string | null
  margin?: string | null
  marginPercent?: string | null
}

/**
 * Whether the reader is shown the margin's figures at all. A figure withheld from a reader
 * «ohne Preise» arrives as null (ADR-370); a bought car (told by its purchase date, never by a
 * price) always has a cost basis, so a bought car without one is a reader without the figures —
 * the screen then shows neither row, never «offen».
 */
export function marginFiguresShown(item: Pick<StockItemRead, 'purchaseDate' | 'purchasePrice' | 'costBasis'>): boolean {
  return !purchaseBooked(item) || item.costBasis != null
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
