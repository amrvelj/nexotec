import type { SalesPricedDealRead } from '../../api/types'

/** Whether the deal carries a trade-in car: the server's own rule (`priced_deal.has_trade_in`), which
 * also decides whether a signed contract puts one on Stock's books. */
export const hasTradeInCar = (deal: SalesPricedDealRead): boolean =>
  Boolean(deal.tradeInVehicleId || deal.tradeInConfigurationId || deal.tradeInVin)
