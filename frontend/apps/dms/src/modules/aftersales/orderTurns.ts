import { createContext, useCallback, useContext, useState } from 'react'
import { notifyManager, type UseQueryResult } from '@tanstack/react-query'
import { NoAnswerError } from '../../api/client'

/**
 * A page of a workshop order has one version (`If-Match`), and its changes take turns (KAN-1686 on
 * «Abschluss», KAN-1689 on the order page). While one is saved, and until the version it made is on
 * screen, `pending` holds every other one: sent with the version before, the server would refuse it as
 * changed by somebody else, though it was the user's own change. So does a reading asked for («Neu
 * laden»): what it brings is not on screen yet. Every button that changes the order waits, seen by the
 * user, so no press is lost.
 *
 * A change nobody answers (KAN-1719, ADR-NEW-1719) may have been saved, so the version on screen may be
 * the one before it: its words are said at once, and the others wait until the order is read again.
 */
export interface OrderTurns {
  /** Which change is being saved: its button says so. */
  busy: string | null
  /** No change can be sent now: every button that makes one is held. */
  pending: boolean
  /** Sends one change, also when its dialog is closed while it is being saved; a refusal is the caller's. */
  takeTurn: (key: string, change: () => Promise<void>) => Promise<void>
}

/** The turns of the page the part stands on. The page provides them; its tabs, cards and dialogs only
 * read them (`useOrderTurns`), so none can be forgotten on the way down. */
export const OrderTurnsContext = createContext<OrderTurns | null>(null)

/** Without a page that takes turns (the list's «Stornieren»), a change is sent at once. */
const ALONE: OrderTurns = { busy: null, pending: false, takeTurn: (_key, change) => change() }

export const useOrderTurns = (): OrderTurns => useContext(OrderTurnsContext) ?? ALONE

/** The readings of a part of the page that are on their way. */
export function useReading() {
  const [reading, setReading] = useState(0)
  const whileReading = useCallback(async (read: () => Promise<unknown>) => {
    setReading((count) => count + 1)
    try {
      await read()
    } finally {
      notifyManager.schedule(() => setReading((count) => count - 1))
    }
  }, [])
  return { reading: reading > 0, whileReading }
}

export interface PageTurns extends OrderTurns {
  /** A change or a reading is on its way; `pending` also holds after a reading that failed. */
  underWay: boolean
  /** Reads the order again. When that fails, the changes are held until a reading succeeds: they would
   * go under the version before. */
  reload: () => Promise<void>
}

/** The page's own side, over the order it reads: one change or reading at a time. */
export function usePageTurns({ refetch, dataUpdatedAt }: Pick<UseQueryResult, 'refetch' | 'dataUpdatedAt'>): PageTurns {
  const [busy, setBusy] = useState<string | null>(null)
  const { reading, whileReading } = useReading()
  const [unreadSince, setUnreadSince] = useState<number | null>(null)
  const underWay = busy !== null || reading
  const pending = underWay || (unreadSince !== null && unreadSince === dataUpdatedAt)

  const reload = useCallback(
    () =>
      whileReading(async () => {
        const read = await refetch()
        setUnreadSince(read.isError ? read.dataUpdatedAt : null)
      }),
    [refetch, whileReading],
  )

  const takeTurn = async (key: string, change: () => Promise<void>) => {
    if (pending) return
    setBusy(key)
    try {
      await change()
    } catch (cause) {
      if (cause instanceof NoAnswerError) void reload()
      throw cause
    } finally {
      // Over once the order it made is on screen, which the cache tells a moment later.
      notifyManager.schedule(() => setBusy(null))
    }
  }

  return { busy, underWay, pending, takeTurn, reload }
}
