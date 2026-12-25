import { useQuery } from '@tanstack/react-query'
import { api } from '../../../../api/client'
import type { OrderClockRead } from '../../../../api/types'

export const orderClocksKey = (orderId: string) => ['service-order', orderId, 'clocks'] as const

/** Everybody's clocks on the order: the list of «Arbeit & Zeit», and who worked on a time to bill («Abschluss»). */
export function useOrderClocks(orderId: string) {
  return useQuery({
    queryKey: orderClocksKey(orderId),
    queryFn: () => api.get<OrderClockRead[]>(`/service-orders/${orderId}/clocks`),
  })
}
