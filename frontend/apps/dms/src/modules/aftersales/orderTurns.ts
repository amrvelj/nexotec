import { createContext, useCallback, useContext, useState } from 'react'
import { notifyManager } from '@tanstack/react-query'

/**
 * A page of a workshop order has one version (`If-Match`), and its changes take turns (KAN-1686 on
 * «Abschluss», KAN-1689 on the order page). While one is saved, and until the version it made is on
 * screen, `pending` holds every other one: sent with the version before, the server would refuse it as
 * changed by somebody else, though it was the user's own change. So does a reading asked for («Neu
 * laden»): what it brings is not on screen yet. Every button that changes the order waits, seen by the
 * user, so no press is lost.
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

/** The page's own side: one change or reading at a time. */
export function usePageTurns(): OrderTurns & { whileReading: (read: () => Promise<unknown>) => Promise<void> } {
  const [busy, setBusy] = useState<string | null>(null)
  const [reading, setReading] = useState(0)
  const pending = busy !== null || reading > 0

  const takeTurn = async (key: string, change: () => Promise<void>) => {
    if (pending) return
    setBusy(key)
    try {
      await change()
    } finally {
      // Over once the order it made is on screen, which the cache tells a moment later.
      notifyManager.schedule(() => setBusy(null))
    }
  }

  const whileReading = useCallback(async (read: () => Promise<unknown>) => {
    setReading((count) => count + 1)
    try {
      await read()
    } finally {
      notifyManager.schedule(() => setReading((count) => count - 1))
    }
  }, [])

  return { busy, pending, takeTurn, whileReading }
}
