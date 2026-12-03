import { useEffect, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { api } from '../../../../api/client'
import type { ServiceOrderRead, VinOtherOrderRead } from '../../../../api/types'

/**
 * KAN-862 PR-3b (Anto, 2026-12-03: «the desk sees and confirms»): the other orders of this car before
 * its VIN — the list the server judges `alsoOrderIds` against. Every one is ticked when the dialog opens
 * and whenever the list is read again (after a 409 `service_order_vin_orders_changed`); it is never read
 * again behind the desk's back (no refetch on focus). The dialog sends the ticked ids and, as
 * `shownOrderIds`, the list it showed: the server refuses any other list (ADR-242 T22). `ticked` is null
 * until the list is there.
 */
export function useVinOtherOrders(order: ServiceOrderRead, enabled: boolean) {
  const query = useQuery({
    queryKey: ['service-order', order.id, 'vin-other-orders'],
    queryFn: () => api.get<VinOtherOrderRead[]>(`/service-orders/${order.id}/vin/other-orders`),
    enabled: enabled && order.vinMissing === true,
    staleTime: 0,
    refetchOnWindowFocus: false,
  })
  const [ticked, setTicked] = useState<Set<string> | null>(null)
  useEffect(() => {
    // Opened again, or read again: every order ticked. (A refetch with the same list keeps its data,
    // so opening is a reason of its own.)
    if (enabled) setTicked(query.data ? new Set(query.data.map((other) => other.id)) : null)
  }, [enabled, query.data])
  const toggle = (id: string) =>
    setTicked((before) => {
      const next = new Set(before ?? [])
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  const shown = query.data ? query.data.map((other) => other.id) : null
  return { query, ticked, shown, toggle }
}
