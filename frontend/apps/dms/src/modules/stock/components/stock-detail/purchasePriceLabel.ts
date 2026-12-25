/**
 * KAN-1265 PR 10 (Anto, 24.12.2026, ruling v: «the board's»): which number the purchase price is,
 * in the board's words — the in-page purchase's field and the bought car's purchase card say the
 * same. From a seller who charges VAT the price is typed without it (ADR-380 (3), KAN-1261); a
 * used car is bought «laut Rechnung» (also one under margin taxation, ADR-380 (7)); a trade-in's
 * is its «Eintauschpreis». `vat` is the tick, or `null` while no seller is known: then the label
 * says only what the number is.
 */
export function purchasePriceLabelKey({ vat, used, tradeIn }: { vat: boolean | null; used: boolean; tradeIn: boolean }): string {
  const key = (name: string) => `stockDetail.purchase.fields.${name}`
  if (tradeIn) return key(vat ? 'tradeInPriceFromVatSeller' : 'tradeInPrice')
  if (vat === null) return key('purchasePrice')
  if (!vat) return key('purchasePriceFromNonVatSeller')
  return key(used ? 'purchasePriceOnInvoiceFromVatSeller' : 'purchasePriceFromVatSeller')
}
