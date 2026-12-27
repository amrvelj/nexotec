import { figureOf, type NumberEntry } from '../../../../shared/numberEntry'

/** The quantity of a package's article as its field holds it, read for the check and for the API. */

/** A unit without decimals takes whole numbers. A fraction is typed and refused, not kept out of the
 * field: without its point «0.5» was 5 pieces (KAN-1652). */
export function fitsUnit(article: { unitTakesDecimals: boolean } | null, quantity: number): boolean {
  return !article || article.unitTakesDecimals || Number.isInteger(quantity)
}

/** The decimal string the API takes (ADR-261), three decimals at most; null while there is no
 * quantity the article's unit takes. */
export function quantityString(article: { unitTakesDecimals: boolean } | null, entry: NumberEntry): string | null {
  const quantity = figureOf(entry)
  if (quantity === '' || quantity <= 0 || !fitsUnit(article, quantity)) return null
  return String(Number(quantity.toFixed(3)))
}
