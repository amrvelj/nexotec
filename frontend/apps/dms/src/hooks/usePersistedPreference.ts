import { useCallback, useEffect, useRef, useState } from 'react'
import { api, ApiError } from '../api/client'
import { clearLocalMirrors, readLocalMirror, writeLocalMirror } from './persistedPreferenceStorage'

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
 */
export function usePersistedPreference<T extends { schemaVersion: number }>(
  scope: string,
  storageKey: string,
  defaults: T
): { value: T; update: (patch: Partial<T>) => void } {
  const [value, setValue] = useState<T>(() => readLocalMirror(storageKey, defaults))
  const writeTimer = useRef<ReturnType<typeof setTimeout> | null>(null)
  // KAN-531 — the write the timer will send, so an unmount (or a scope
  // change) can send it at once instead of leaving it on the timer.
  const pendingWrite = useRef<T | null>(null)
  const defaultsRef = useRef(defaults)
  defaultsRef.current = defaults
  // KAN-946: bumped by a reset, so a first read still on its way cannot put the old value back.
  const resetEpoch = useRef(0)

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
        setValue(defaultsRef.current)
      },
    }
    mountedScopes.add(entry)
    return () => {
      mountedScopes.delete(entry)
    }
  }, [scope])

  useEffect(() => {
    // Sends a write still waiting on its debounce at once, under this scope.
    const flushPending = (keepalive: boolean) => {
      if (!writeTimer.current) return
      clearTimeout(writeTimer.current)
      writeTimer.current = null
      const pending = pendingWrite.current
      pendingWrite.current = null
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
      flushPending(false)
    }
  }, [scope])

  useEffect(() => {
    const epoch = resetEpoch.current
    api
      .get<{ payload: Partial<T> }>(`/me/preferences/${scope}`)
      .then((res) => {
        if (resetEpoch.current !== epoch) return // reset since this read left: the row is gone
        if (Object.keys(res.payload).length > 0) {
          // The server's answer is also the next load's optimistic mirror, so
          // the first frame paints with it (KAN-104 item 2: a new user's
          // starting language comes from the server, never from this browser's
          // last user).
          setValue((current) => {
            const next = { ...current, ...res.payload }
            writeLocalMirror(storageKey, next)
            return next
          })
        }
      })
      .catch(() => {
        // Never blocks the UI on a failed read — local mirror / defaults stand.
      })
    // Deliberately runs once per distinct scope, not on every render.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [scope])

  const persist = useCallback(
    (next: T) => {
      writeLocalMirror(storageKey, next)
      if (writeTimer.current) clearTimeout(writeTimer.current)
      pendingWrite.current = next
      writeTimer.current = setTimeout(() => {
        writeTimer.current = null
        pendingWrite.current = null
        sendPreference(scope, next)
      }, WRITE_DEBOUNCE_MS)
    },
    [scope, storageKey]
  )

  const update = useCallback(
    (patch: Partial<T>) => {
      setValue((current) => {
        const next = { ...current, ...patch }
        persist(next)
        return next
      })
    },
    [persist]
  )

  return { value, update }
}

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

/** Preference writes on their way to the server (KAN-946: a reset waits for them). */
const writesInFlight = new Set<Promise<unknown>>()

/**
 * KAN-946 — UI/UX Specification, «Global reset»: deletes every stored scope
 * under `scopePrefix` through `remove` (the server's own delete), then clears
 * their local mirrors (`storageKeyPrefix`) and puts every mounted screen
 * holding one back to its module default — at once, without a reload, so
 * the screen underneath is never lost. A write still waiting on its debounce
 * is dropped first and one already sent is waited for, so neither lands
 * after the delete and stores the old layout again. A failed delete changes
 * nothing: the dropped writes are sent after all, and the error is the caller's.
 */
export async function resetPersistedScopes(
  scopePrefix: string,
  storageKeyPrefix: string,
  remove: () => Promise<unknown>,
): Promise<void> {
  const affected = [...mountedScopes].filter((entry) => entry.scope.startsWith(scopePrefix))
  const dropped = affected.map((entry) => [entry, entry.takePending()] as const)
  // A failed keepalive write is sent again from its own catch, so wait until none is left.
  while (writesInFlight.size > 0) await Promise.allSettled([...writesInFlight])
  try {
    await remove()
  } catch (err) {
    for (const [entry, pending] of dropped) if (pending != null) entry.resend(pending)
    throw err
  }
  clearLocalMirrors(storageKeyPrefix)
  for (const entry of affected) entry.reset()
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
  latestSendPerScope.set(scope, send)
  const write = api.put(`/me/preferences/${scope}`, payload, undefined, { keepalive })
  writesInFlight.add(write)
  void write.then(
    () => writesInFlight.delete(write),
    () => writesInFlight.delete(write),
  )
  write.catch((err) => {
    if (keepalive && !(err instanceof ApiError)) {
      if (latestSendPerScope.get(scope) === send) sendPreference(scope, payload, false)
      return
    }
    console.error(`Failed to persist "${scope}" preferences:`, err instanceof ApiError ? err.message : err)
  })
}
