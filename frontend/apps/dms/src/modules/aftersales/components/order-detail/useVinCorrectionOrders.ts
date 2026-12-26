import { useEffect, useMemo, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { api } from '../../../../api/client'
import type { ServiceOrderRead, VinCorrectionRead } from '../../../../api/types'

/**
 * KAN-935: what «VIN korrigieren» reaches — the VIN the car carries now, its plate and the other orders. An order
 * that names the car the VIN was entered on always follows; of the further ones its stays held, the desk
 * says which are this car's, starting from the server's proposal — orders naming one other typed car
 * (`vehicleConfigurationId`) together, as the server takes them. `following` and `shown` are what the
 * dialog sends (`alsoOrderIds`, `shownOrderIds`: the server refuses any other list, ADR-242 T22) and are
 * null until the list is there and while a read failed — read as `useVinOtherOrders` reads its own.
 */
export function useVinCorrectionOrders(order: ServiceOrderRead, enabled: boolean) {
  const query = useQuery({
    queryKey: ['service-order', order.id, 'vin-correction'],
    queryFn: () => api.get<VinCorrectionRead>(`/service-orders/${order.id}/vin-correction`),
    enabled,
    staleTime: 0,
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
  })
  // The orders the desk decided otherwise than proposed.
  const [turned, setTurned] = useState<ReadonlySet<string>>(() => new Set())
  useEffect(() => {
    if (enabled) setTurned(new Set()) // opened (again): as proposed
  }, [enabled])
  const listed = query.isError ? undefined : query.data
  const following = useMemo(
    () =>
      listed
        ? new Set(listed.orders.filter((o) => o.alwaysFollows || o.proposed !== turned.has(o.id)).map((o) => o.id))
        : null,
    [listed, turned],
  )
  const shown = useMemo(() => (listed ? listed.orders.map((o) => o.id) : null), [listed])
  const toggle = (id: string) =>
    setTurned((before) => {
      const next = new Set(before)
      const car = listed?.orders.find((o) => o.id === id)?.vehicleConfigurationId
      const together = car ? listed.orders.filter((o) => o.vehicleConfigurationId === car).map((o) => o.id) : [id]
      for (const each of together) {
        if (next.has(each)) next.delete(each)
        else next.add(each)
      }
      return next
    })
  const reread = () => {
    setTurned(new Set())
    void query.refetch()
  }
  return { query, vin: listed?.vin ?? null, plate: listed?.plate ?? null, following, shown, toggle, reread }
}
