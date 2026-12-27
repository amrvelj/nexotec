import { useCallback, useContext, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '../../../../api/client'
import type { BillingRead, ServiceOrderRead } from '../../../../api/types'
import { isStaleVersion } from '../../../../shared/apiRefusal'
import { OrderTurnsContext, usePageTurns, type OrderTurns } from '../../orderTurns'

/** The order's one billing read, per version of the order (the handover's dialog reads it too). */
export const orderBillingKey = (orderId: string, version: number) => ['service-order-billing', orderId, version] as const

/**
 * KAN-1266 — the order's billing (KAN-816) as «Abschluss» and the order's «Übersicht» read and change
 * it. Asked anew each time the screen opens: a clock corrected or stopped elsewhere opens a chosen
 * time again without moving the order's version. Every change is sent with the version read
 * (If-Match) and answers the billing as it is now; the order is then read again, and only then is
 * the change over.
 *
 * The changes take turns with the page's others (`orderTurns.ts`, KAN-1686): on «Abschluss» this hook
 * holds the turns and hands them down; in «Übersicht» it takes the order page's. A change of the
 * billing also waits until the billing of the order's newest version is there.
 */
export function useOrderBilling(order: ServiceOrderRead, reloadOrder: () => Promise<unknown>) {
  const queryClient = useQueryClient()
  const own = usePageTurns()
  const turns = useContext(OrderTurnsContext) ?? own
  const { whileReading } = own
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
  const pending = turns.pending || own.pending || query.isPlaceholderData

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
    setError(null)
    let saved = false
    await turns.takeTurn(key, async () => {
      try {
        accept(await run(billing.version, accept))
        await reloadOrder()
        saved = true
      } catch (cause) {
        setError({ part, cause })
        // What holds the change may be new here (a clock that started): read it. A stale version is
        // the user's to reload («Neu laden»), never answered behind the page.
        if (!isStaleVersion(cause)) await Promise.all([refetch(), reloadOrder()])
      }
    })
    return saved
  }

  /** A change that answers the order and not its billing (the quality check, «Erledigt für», the
   * handover): it takes its turn too, also when its dialog is closed while it is being saved. */
  const takeTurn: OrderTurns['takeTurn'] = async (key, change) => {
    if (!pending) await turns.takeTurn(key, change)
  }

  const reload = useCallback(async () => {
    setError(null)
    await whileReading(() => Promise.all([refetch(), reloadOrder()]))
  }, [refetch, reloadOrder, whileReading])

  const clearError = useCallback(() => setError(null), [])

  return {
    billing,
    loadError: query.isError && !billing ? query.error : null,
    busy: turns.busy,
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
