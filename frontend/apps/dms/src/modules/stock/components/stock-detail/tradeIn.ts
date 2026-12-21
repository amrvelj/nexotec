import type { StockItemRead } from '../../../../api/types'

/** KAN-572: a pipeline item a contract's confirmation created for its
 * trade-in (`pipelineRef` `contract:<id>:trade_in`, services/pipeline.py) —
 * the one kind of car that can go back to a contact. */
export function isTradeInStockItem(item: Pick<StockItemRead, 'pipelineRef'>): boolean {
  return /^contract:[^:]+:trade_in$/.test(item.pipelineRef ?? '')
}

/** KAN-1065: a trade-in's car — its contract's trade-in (`…:trade_in`) or
 * the VIN that contract holds. It stays one after its purchase is booked:
 * both are kept. KAN-1265: the car page's «Eintausch». */
export function isTradeInCar(item: Pick<StockItemRead, 'pipelineRef' | 'tradeInVin'>): boolean {
  return item.pipelineRef?.endsWith(':trade_in') === true || item.tradeInVin != null
}
