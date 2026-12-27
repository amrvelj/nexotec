import { useCallback, useState } from 'react'
import { notifyManager, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '../../../../api/client'
import type { BillingRead, ServiceOrderRead } from '../../../../api/types'
import { isStaleVersion } from '../../../../shared/apiRefusal'

/** The order's one billing read, per version of the order (the handover's dialog reads it too). */
export const orderBillingKey = (orderId: string, version: number) => ['service-order-billing', orderId, version] as const

/**
 * KAN-1266 — the order's billing (KAN-816) as «Abschluss» and the order's «Übersicht» read and change
 * it. Asked anew each time the screen opens: a clock corrected or stopped elsewhere opens a chosen
 * time again without moving the order's version. Every change is sent with the version read
 * (If-Match) and answers the billing as it is now; the order is then read again, and only then is
 * the change over.
 *
 * KAN-1686: the page has one version, and its changes take turns. While one is saved, and until the
 * billing of the order's newest version is there, `pending` holds every other one: sent with the
 * version before, the server would refuse it as changed by somebody else, though it was the user's
 * own change. So does a reading asked for («Neu laden», a clock corrected): what it brings is not on
 * screen yet. Every button that changes the order waits, seen by the user, so no press is lost.
 */
export function useOrderBilling(order: ServiceOrderRead, reloadOrder: () => Promise<unknown>) {
  const queryClient = useQueryClient()
  const [busy, setBusy] = useState<string | null>(null)
  const [reading, setReading] = useState(0)
  const [error, setError] = useState<{ part: string; cause: unknown } | null>(null)
  const query = useQuery({
    queryKey: orderBillingKey(order.id, order.version),
    queryFn: () => api.get<BillingRead>(`/service-orders/${order.id}/billing`),
    refetchOnMount: 'always',
    // While the order's next version is read, the last answer of this order stays on screen.
    placeholderData: (previous: BillingRead | undefined) => (previous?.orderId === order.id ? previous : undefined),
  })
  const billing = query.data
  const { refetch } = query
  // The placeholder is the last version's answer, the new one on its way.
  const pending = busy !== null || reading > 0 || query.isPlaceholderData
  /** The change is over once the order it made is on screen, which the cache tells a moment later. */
  const endTurn = () => notifyManager.schedule(() => setBusy(null))

  /** One change at a time (`pending`). `part` names the place on the page that shows the refusal;
   * `run` may take several steps and hands each answer to `accept`, so a later refusal never leaves
   * an old version on screen. */
  const write = async (
    part: string,
    run: (version: number, accept: (read: BillingRead) => void) => Promise<BillingRead>,
    key: string = part,
  ): Promise<boolean> => {
    if (!billing || pending) return false
    const accept = (read: BillingRead) => {
      queryClient.setQueryData(orderBillingKey(order.id, order.version), read)
      queryClient.setQueryData(orderBillingKey(order.id, read.version), read)
    }
    setBusy(key)
    setError(null)
    try {
      accept(await run(billing.version, accept))
      await reloadOrder()
      return true
    } catch (cause) {
      setError({ part, cause })
      // What holds the change may be new here (a clock that started): read it. A stale version is
      // the user's to reload («Neu laden»), never answered behind the page.
      if (!isStaleVersion(cause)) await Promise.all([refetch(), reloadOrder()])
      return false
    } finally {
      endTurn()
    }
  }

  /** A change that answers the order and not its billing (the quality check, «Erledigt für», the
   * handover): it takes its turn too, also when its dialog is closed while it is being saved. */
  const takeTurn = async (key: string, change: () => Promise<void>): Promise<void> => {
    if (pending) return
    setBusy(key)
    try {
      await change()
    } finally {
      endTurn()
    }
  }

  const reload = useCallback(async () => {
    setError(null)
    setReading((count) => count + 1)
    try {
      await Promise.all([refetch(), reloadOrder()])
    } finally {
      notifyManager.schedule(() => setReading((count) => count - 1))
    }
  }, [refetch, reloadOrder])

  const clearError = useCallback(() => setError(null), [])

  return {
    billing,
    loadError: query.isError && !billing ? query.error : null,
    /** Which change is being saved: its button says so. */
    busy,
    /** No change can be sent now: every button that makes one is held. */
    pending,
    errorAt: (part: string): unknown => (error?.part === part ? error.cause : null),
    clearError,
    write,
    takeTurn,
    reload,
    refetch,
  }
}

export type OrderBilling = ReturnType<typeof useOrderBilling>
/** What a change beside `write` needs to take its turn (KAN-1686). */
export type ChangeTurns = Pick<OrderBilling, 'busy' | 'pending' | 'takeTurn'>
