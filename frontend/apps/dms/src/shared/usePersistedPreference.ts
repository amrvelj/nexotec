import { useCallback, useEffect, useRef, useState } from 'react'
import { api, ApiError } from '../api/client'
import { useAuth } from '../auth/AuthContext'
import { signedInUserId } from '../auth/signedInUser'
import { clearLocalMirrors, readLocalMirror, userMirrorKey, writeLocalMirror } from './persistedPreferenceStorage'

const WRITE_DEBOUNCE_MS = 500

/**
 * § User-Level Preference Persistence — the generic mechanics under EVERY
 * `/v1/me/preferences/{scope}` consumer: an optimistic local mirror read
 * synchronously on mount ("the grid paints in the correct layout on the
 * very first frame... the server is the source of truth"), a debounced
 * 500ms PUT, server-wins-on-conflict once the GET resolves, and "never
 * block: a failed preference write is logged, never surfaces an error
 * toast." This is `useUiPreferences.ts`'s own original implementation,
 * generalized over an arbitrary `scope`/payload shape instead of the one
 * hardcoded `ui` scope it was written against — `useUiPreferences` and the
 * newer `useGridPreferences`/`useSavedViews` all build on this one hook
 * rather than each re-implementing the same debounce/mirror machinery.
 *
 * KAN-1655 — a preference is the signed-in user's: his mirror carries his id
 * (`userMirrorKey`), and when another user takes over a mounted screen it
 * starts from that user's own mirror; a write of the first one still waiting
 * is dropped, for it would be stored under the second one's name. Without a
 * user nothing is read or stored.
 */
export function usePersistedPreference<T extends { schemaVersion: number }>(
  scope: string,
  storageKey: string,
  defaults: T
): { value: T; update: (patch: Partial<T>) => void } {
  const userId = useAuth().user?.id ?? null
  const mirrorKey = userId === null ? null : userMirrorKey(storageKey, userId)
  const [held, setHeld] = useState(() => ({ mirrorKey, value: readMirror(mirrorKey, defaults) }))
  let value = held.value
  if (held.mirrorKey !== mirrorKey) {
    // Another user, or another scope: his own mirror, before anything of the one before is drawn.
    value = readMirror(mirrorKey, defaults)
    setHeld({ mirrorKey, value })
  }
  const setValue = useCallback((next: (current: T) => T) => {
    setHeld((current) => ({ ...current, value: next(current.value) }))
  }, [])
  const writeTimer = useRef<ReturnType<typeof setTimeout> | null>(null)
  // KAN-531 — the write the timer will send, so an unmount (or a scope
  // change) can send it at once instead of leaving it on the timer.
  const pendingWrite = useRef<T | null>(null)
  const defaultsRef = useRef(defaults)
  defaultsRef.current = defaults
  // KAN-946: bumped by a reset, so a first read still on its way cannot put the old value back.
  const resetEpoch = useRef(0)
  const resetsSeen = useRef(finishedResets.length)

  // KAN-946 — this scope can be reset from outside (the user menu's
  // «Alle Grid-Layouts zurücksetzen», `resetPersistedScopes`).
  useEffect(() => {
    const entry: MountedScope = {
      scope,
      takePending: () => {
        if (writeTimer.current) clearTimeout(writeTimer.current)
        writeTimer.current = null
        const pending = pendingWrite.current
        pendingWrite.current = null
        return pending
      },
      resend: (payload) => sendPreference(scope, payload),
      reset: () => {
        resetEpoch.current += 1
        resetsSeen.current = finishedResets.length
        setValue(() => defaultsRef.current)
      },
    }
    mountedScopes.add(entry)
    // KAN-1925: a reset that finished since this screen read its mirror did not find it here. Not solved by entering
    // the register before the paint: the screen would leave it earlier too, with its last write not yet sent.
    if (finishedResets.slice(resetsSeen.current).some((prefix) => scope.startsWith(prefix))) entry.reset()
    resetsSeen.current = finishedResets.length
    return () => {
      mountedScopes.delete(entry)
    }
  }, [scope, setValue])

  useEffect(() => {
    const dropPending = () => {
      if (writeTimer.current) clearTimeout(writeTimer.current)
      writeTimer.current = null
      const pending = pendingWrite.current
      pendingWrite.current = null
      return pending
    }
    // Sends a write still waiting on its debounce at once, under this scope.
    const flushPending = (keepalive: boolean) => {
      const pending = dropPending()
      if (pending) sendPreference(scope, pending, keepalive)
    }
    // KAN-532 — closing or reloading the tab runs no React cleanup, so the
    // page being hidden sends the pending write now, with `keepalive` so it
    // outlives the page. `visibilitychange` to hidden is the signal a mobile
    // browser reliably gives before it discards a tab; `pagehide` covers the
    // close and the back/forward cache. While the page stays visible the
    // debounce is untouched.
    const onPageHide = () => flushPending(true)
    const onVisibilityChange = () => {
      if (document.visibilityState === 'hidden') flushPending(true)
    }
    window.addEventListener('pagehide', onPageHide)
    document.addEventListener('visibilitychange', onVisibilityChange)
    return () => {
      window.removeEventListener('pagehide', onPageHide)
      document.removeEventListener('visibilitychange', onVisibilityChange)
      // KAN-531 — runs on unmount and before a scope change, with this
      // scope: a write still waiting on its debounce goes out now, under the
      // scope it was made for — never 500 ms after its screen has gone.
      if (signedInUserId() === userId) flushPending(false)
      else dropPending()
    }
  }, [scope, userId])

  useEffect(() => {
    if (mirrorKey === null) return
    const epoch = resetEpoch.current
    let left = false
    api
      // The user's own, whichever Betrieb is on once it answers; `left` says when it is no longer his (KAN-1645).
      .get<{ payload: Partial<T> }>(`/me/preferences/${scope}`, undefined, { outlivesSession: true })
      .then((res) => {
        if (left) return // another user or scope since
        if (resetEpoch.current !== epoch) return // reset since this read left: the row is gone
        if (Object.keys(res.payload).length > 0) {
          // The server's answer is also the next load's optimistic mirror, so
          // the first frame paints with it (KAN-104 item 2: a new user's
          // starting language comes from the server, never from this browser's
          // last user).
          setValue((current) => {
            const next = { ...current, ...res.payload }
            writeLocalMirror(mirrorKey, next)
            return next
          })
        }
      })
      .catch(() => {
        // Never blocks the UI on a failed read — local mirror / defaults stand.
      })
    return () => {
      left = true
    }
  }, [scope, mirrorKey, setValue])

  const persist = useCallback(
    (next: T) => {
      if (mirrorKey === null) return
      writeLocalMirror(mirrorKey, next)
      if (writeTimer.current) clearTimeout(writeTimer.current)
      pendingWrite.current = next
      writeTimer.current = setTimeout(() => {
        writeTimer.current = null
        pendingWrite.current = null
        sendPreference(scope, next)
      }, WRITE_DEBOUNCE_MS)
    },
    [scope, mirrorKey]
  )

  const update = useCallback(
    (patch: Partial<T>) => {
      setValue((current) => {
        const next = { ...current, ...patch }
        persist(next)
        return next
      })
    },
    [persist, setValue]
  )

  return { value, update }
}

const readMirror = <T,>(mirrorKey: string | null, defaults: T): T =>
  mirrorKey === null ? defaults : readLocalMirror(mirrorKey, defaults)

interface MountedScope {
  scope: string
  /** The write still waiting on its debounce, taken off the timer (null: none). */
  takePending: () => unknown
  resend: (payload: unknown) => void
  /** Back to the module default, without writing it (the server holds no row). */
  reset: () => void
}

/** Every scope a mounted screen holds right now (KAN-946). */
const mountedScopes = new Set<MountedScope>()

/** The scope prefix of every reset that finished since the page loaded (KAN-1925). */
const finishedResets: string[] = []

/** Preference writes on their way to the server (KAN-946: a reset waits for them). */
const writesInFlight = new Set<Promise<unknown>>()

/**
 * KAN-946 — UI/UX Specification, «Global reset»: deletes every stored scope
 * under `scopePrefix` through `remove` (the server's own delete), then clears
 * this user's local mirrors of them (`storageKeyPrefix`) and puts every mounted screen
 * holding one back to its module default — at once, without a reload, so
 * the screen underneath is never lost. A write still waiting on its debounce
 * is dropped first and one already sent is waited for, so neither lands
 * after the delete and stores the old layout again. A failed delete changes
 * nothing: the dropped writes are sent after all, and the error is the caller's.
 */
export async function resetPersistedScopes(
  scopePrefix: string,
  storageKeyPrefix: string,
  userId: string,
  remove: () => Promise<unknown>,
): Promise<void> {
  const affected = () => [...mountedScopes].filter((entry) => entry.scope.startsWith(scopePrefix))
  const dropped = affected().map((entry) => [entry, entry.takePending()] as const)
  // A failed keepalive write is sent again from its own catch, so wait until none is left.
  while (writesInFlight.size > 0) await Promise.allSettled([...writesInFlight])
  try {
    await remove()
  } catch (err) {
    for (const [entry, pending] of dropped) if (pending != null) entry.resend(pending)
    throw err
  }
  clearLocalMirrors(storageKeyPrefix, userId)
  finishedResets.push(scopePrefix)
  // KAN-1925: asked again, for a screen opened while the server was deleting; what was changed meanwhile goes too.
  for (const entry of affected()) {
    entry.takePending()
    entry.reset()
  }
}

/** The latest write sent per scope — a resend is made only while its write
 * is still the latest (KAN-532). */
const latestSendPerScope = new Map<string, number>()
let sendCounter = 0

/** "Never block: a failed preference write is logged, never surfaces an error toast."
 *
 * KAN-532 — a keepalive send that fails without an API answer (a rejected
 * fetch, not an `ApiError`) is sent again as an ordinary request, so hiding
 * the page never loses a write the debounce would have delivered. The case it
 * is for: the browser refuses a keepalive body once its in-flight keepalive
 * bytes would pass 64 KiB, while the server accepts up to 64 KiB per scope.
 * A rejection cannot say whether the request reached the server, and the PUT
 * is last-write-wins, so the resend is made only while no newer write for
 * the scope has been sent since: a late failure never puts an older value
 * back over a newer one. An `ApiError` is the server's answer and is not
 * retried. */
function sendPreference(scope: string, payload: unknown, keepalive = false): void {
  const send = ++sendCounter
  const userId = signedInUserId()
  latestSendPerScope.set(scope, send)
  // It writes nothing back, and a reset waits for its answer (KAN-1645).
  const write = api.put(`/me/preferences/${scope}`, payload, undefined, { keepalive, outlivesSession: true })
  writesInFlight.add(write)
  void write.then(
    () => writesInFlight.delete(write),
    () => writesInFlight.delete(write),
  )
  write.catch((err) => {
    if (keepalive && !(err instanceof ApiError)) {
      // KAN-1655: nor under the name of whoever signed in meanwhile.
      if (latestSendPerScope.get(scope) === send && signedInUserId() === userId) sendPreference(scope, payload, false)
      return
    }
    console.error(`Failed to persist "${scope}" preferences:`, err instanceof ApiError ? err.message : err)
  })
}
