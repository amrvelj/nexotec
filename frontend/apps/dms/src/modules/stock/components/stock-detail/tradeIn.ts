import type { StockItemRead } from '../../../../api/types'

/** The one test of a trade-in's car: a pipeline item a contract's
 * confirmation created for its trade-in (KAN-572: `pipelineRef`
 * `contract:<id>:trade_in`, services/pipeline.py), or one carrying the VIN
 * that contract holds (KAN-536, KAN-1065). Both stay after the purchase is
 * booked, so a bought trade-in is still one — the one kind of car that can go
 * back to a contact («Einkauf stornieren»), the Details tab's trade-in value
 * and VIN, and the car page's «Eintausch» (KAN-1265). */
export function isTradeInStockItem(item: Pick<StockItemRead, 'pipelineRef' | 'tradeInVin'>): boolean {
  return /^contract:[^:]+:trade_in$/.test(item.pipelineRef ?? '') || item.tradeInVin != null
}
