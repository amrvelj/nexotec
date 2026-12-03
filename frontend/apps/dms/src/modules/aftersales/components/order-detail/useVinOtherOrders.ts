import { useEffect, useMemo, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { api } from '../../../../api/client'
import type { ServiceOrderRead, VinOtherOrderRead } from '../../../../api/types'

/**
 * KAN-862 PR-3b (Anto, 2026-12-03: «the desk sees and confirms»): the other orders of this car before
 * its VIN — the list the server judges `alsoOrderIds` against. Every one is ticked when the dialog opens
 * and when the list is read again on purpose (`reread`: after a 409 `service_order_vin_orders_changed`,
 * which says so, or a failed read); the list is not refetched on focus or reconnect, and whatever reads
 * it, an order the desk unticked stays unticked while it is listed. The dialog sends the ticked ids and,
 * as `shownOrderIds`, the list on screen: the server refuses any other list (ADR-242 T22). `ticked` and
 * `shown` are null until the list is there, and while a read failed (the old list is no longer on screen).
 */
export function useVinOtherOrders(order: ServiceOrderRead, enabled: boolean) {
  const query = useQuery({
    queryKey: ['service-order', order.id, 'vin-other-orders'],
    queryFn: () => api.get<VinOtherOrderRead[]>(`/service-orders/${order.id}/vin/other-orders`),
    enabled: enabled && order.vinMissing === true,
    staleTime: 0,
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
  })
  const [unticked, setUnticked] = useState<ReadonlySet<string>>(() => new Set())
  useEffect(() => {
    if (enabled) setUnticked(new Set()) // opened (again): every order ticked
  }, [enabled])
  const listed = query.isError ? undefined : query.data
  const ticked = useMemo(
    () => (listed ? new Set(listed.filter((other) => !unticked.has(other.id)).map((other) => other.id)) : null),
    [listed, unticked],
  )
  const shown = useMemo(() => (listed ? listed.map((other) => other.id) : null), [listed])
  const toggle = (id: string) =>
    setUnticked((before) => {
      const next = new Set(before)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  const reread = () => {
    setUnticked(new Set())
    void query.refetch()
  }
  return { query, ticked, shown, toggle, reread }
}
