import { useQueryClient } from '@tanstack/react-query'
import { api } from '../../../../api/client'
import type { StockItemOrderUpdate, StockItemRead } from '../../../../api/types'
import { stockItemWritten } from './stockItemWritten'

/** The order as the car carries it. */
export type OrderedCar = Pick<StockItemRead, 'orderedFromContactId' | 'orderedFromLabel' | 'orderDate' | 'expectedDelivery'>

/** Whether the car carries any of the order's facts: «Bestellung ändern» then, «Bestellung erfassen» before (ruling a). */
export function orderKnown(order: OrderedCar): boolean {
  return order.orderedFromContactId != null || order.orderDate != null || order.expectedDelivery != null
}

/**
 * KAN-1265 PR 9a-2: «Bestellung speichern» — `PATCH …/order` under the car's If-Match. The answer is
 * the car, put in its cache, and every read worked out from it is read again (the «Verlauf» gains the
 * order's entries). A refusal is the caller's to say.
 */
export function useCarOrder(item: Pick<StockItemRead, 'id' | 'version'>) {
  const queryClient = useQueryClient()
  return async (change: StockItemOrderUpdate): Promise<void> => {
    const updated = await api.patch<StockItemRead>(`/inventory/stock-items/${item.id}/order`, change, {
      'If-Match': String(item.version),
    })
    stockItemWritten(queryClient, updated)
  }
}
