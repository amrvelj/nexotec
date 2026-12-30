/**
 * KAN-1811: the session is a cookie, shared by every tab of the browser. When one tab changes it — another person
 * signs in, the Betrieb is switched, somebody signs out — every other tab would go on showing the person and the
 * Betrieb it read, while its requests ran as the new session: an entry made there would be saved in the wrong name or
 * the wrong Betrieb. So the tab that changes the session says so to the others, naming who holds it now
 * (`<userId>/<dealershipId>`, the holder of `holderOfTheCache.ts`, or `null` once signed out), and each of them
 * starts afresh with the session that is on (`AuthContext.tsx`).
 *
 * A `BroadcastChannel` where the browser has one, else a `storage` event: both reach the browser's other tabs. A tab
 * knows its own notices by its id and does not act on them.
 */

const CHANNEL = 'dms.session'
const STORAGE_KEY = 'dms.session.changed'

export type SessionHolder = string | null

interface Notice {
  holder: SessionHolder
  /** The tab that changed the session. */
  from: string
  /** Two notices naming one holder must both arrive: a `storage` event fires only for a changed value. */
  nonce: string
}

export interface SessionTab {
  /** Tells the other tabs that this one has just changed the session to `holder`. */
  announce: (holder: SessionHolder) => void
  /** Calls `listener` with the holder another tab has changed the session to. Returns the unsubscribe. */
  listen: (listener: (holder: SessionHolder) => void) => () => void
  close: () => void
}

function randomId(): string {
  return typeof crypto !== 'undefined' && 'randomUUID' in crypto ? crypto.randomUUID() : `${Date.now()}-${Math.random()}`
}

function asNotice(data: unknown): Notice | null {
  if (typeof data !== 'object' || data === null) return null
  const { holder, from } = data as Partial<Notice>
  if (typeof from !== 'string' || (holder !== null && typeof holder !== 'string')) return null
  return data as Notice
}

/** This tab's end of the conversation between the browser's tabs about the session. */
export function openSessionTab(): SessionTab {
  const id = randomId()
  const channel = typeof BroadcastChannel === 'function' ? new BroadcastChannel(CHANNEL) : null

  const announce = (holder: SessionHolder) => {
    const notice: Notice = { holder, from: id, nonce: randomId() }
    if (channel) {
      channel.postMessage(notice)
      return
    }
    try {
      window.localStorage.setItem(STORAGE_KEY, JSON.stringify(notice))
    } catch {
      // No storage (a window that refuses it): the other tabs learn of it at their next refused request.
    }
  }

  const listen = (listener: (holder: SessionHolder) => void) => {
    const hear = (data: unknown) => {
      const notice = asNotice(data)
      if (notice && notice.from !== id) listener(notice.holder)
    }
    if (channel) {
      const onMessage = (event: MessageEvent) => hear(event.data)
      channel.addEventListener('message', onMessage)
      return () => channel.removeEventListener('message', onMessage)
    }
    const onStorage = (event: StorageEvent) => {
      if (event.key !== STORAGE_KEY || event.newValue == null) return
      try {
        hear(JSON.parse(event.newValue))
      } catch {
        // Not ours.
      }
    }
    window.addEventListener('storage', onStorage)
    return () => window.removeEventListener('storage', onStorage)
  }

  return { announce, listen, close: () => channel?.close() }
}
