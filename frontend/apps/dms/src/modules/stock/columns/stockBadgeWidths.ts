import { columnWidthForBadge } from '@nexotec/ui-kit'
import type { StockItemCondition, StockLifecycleStatus, StockReservationState } from '../../../api/types'
import { translatedStockConditionLabel, translatedStockLifecycleLabel, translatedStockReservationLabel } from '../stockOptions'

// Records over the schema's types, so a value the backend adds fails `tsc` until it is listed here.
const CONDITIONS: Record<StockItemCondition, true> = { new: true, used: true, demo: true, tagesz: true }
const LIFECYCLE: Record<StockLifecycleStatus, true> = { pipeline: true, in_stock: true, storno_pending: true }
const RESERVATION: Record<StockReservationState, true> = { none: true, reserved: true }

/** KAN-1833: the stock list's badge columns, each as wide as its longest text in the UI language: «Immatriculation
 * journalière» was cut at the 144 px that «Tageszulassung» needs, «Storno ausstehend» at 132 px. */
export function stockBadgeWidths(t: (key: string) => string) {
  return {
    condition: columnWidthForBadge((Object.keys(CONDITIONS) as StockItemCondition[]).map((c) => translatedStockConditionLabel(t, c))),
    lifecycleStatus: columnWidthForBadge((Object.keys(LIFECYCLE) as StockLifecycleStatus[]).map((s) => translatedStockLifecycleLabel(t, s))),
    reservationState: columnWidthForBadge((Object.keys(RESERVATION) as StockReservationState[]).map((s) => translatedStockReservationLabel(t, s))),
  }
}
