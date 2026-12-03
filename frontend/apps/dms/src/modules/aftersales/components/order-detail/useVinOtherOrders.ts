import { useEffect, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { api } from '../../../../api/client'
import type { ServiceOrderRead, VinOtherOrderRead } from '../../../../api/types'

/**
 * KAN-862 PR-3b (Anto, 2026-12-03: «the desk sees and confirms»): the other orders of this car before
 * its VIN — the list the server judges `alsoOrderIds` against. Every one is ticked when the list arrives;
 * the ticked ids are what the dialog sends. `ticked` is null until the list is there.
 */
export function useVinOtherOrders(order: ServiceOrderRead, enabled: boolean) {
  const query = useQuery({
    queryKey: ['service-order', order.id, 'vin-other-orders'],
    queryFn: () => api.get<VinOtherOrderRead[]>(`/service-orders/${order.id}/vin/other-orders`),
    enabled: enabled && order.vinMissing === true,
    staleTime: 0,
  })
  const [ticked, setTicked] = useState<Set<string> | null>(null)
  useEffect(() => {
    // A fresh list (opened again, or refetched after a refusal) starts with every order ticked.
    setTicked(query.data ? new Set(query.data.map((other) => other.id)) : null)
  }, [query.data])
  const toggle = (id: string) =>
    setTicked((before) => {
      const next = new Set(before ?? [])
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  return { query, ticked, toggle }
}
