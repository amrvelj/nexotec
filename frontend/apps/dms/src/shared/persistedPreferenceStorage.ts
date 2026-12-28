/**
 * The pure half of `usePersistedPreference` — reading/writing the
 * localStorage optimistic mirror, framework-free so it's testable without
 * mounting a hook (no `renderHook`/testing-library dependency in this
 * workspace). Extracted from `useUiPreferences.ts`'s own original
 * `readLocalMirror`, which this generalizes to an arbitrary payload shape
 * and storage key instead of the one hardcoded `ui` scope.
 */
const MIRROR_PREFIX = 'dms.preferences.'

/** The `ui` scope's name here (`useUiPreferences`). With a user in it, that user's mirror; the bare key
 * is the browser's own and holds one thing, the language used last, which i18n reads at start so the
 * sign-in page opens in it (KAN-438). */
export const UI_PREFERENCES_STORAGE_KEY = `${MIRROR_PREFIX}ui`

/**
 * KAN-1655 — whose mirror it is, in its key: on a shared desk the next person never sees, nor stores
 * under his own name, the layouts, saved views and folded cards of the one before, and whoever comes
 * back still paints his first frame with his own.
 */
export const userMirrorKey = (storageKey: string, userId: string): string => `${storageKey}@${userId}`

/** The language the sign-in page opens in from now on (KAN-438). */
export function rememberUiLanguage(uiLanguage: string): void {
  writeLocalMirror(UI_PREFERENCES_STORAGE_KEY, { schemaVersion: 1, uiLanguage })
}

export function readLocalMirror<T>(storageKey: string, defaults: T): T {
  try {
    const raw = localStorage.getItem(storageKey)
    if (!raw) return defaults
    const parsed = JSON.parse(raw) as Partial<T>
    return { ...defaults, ...parsed }
  } catch {
    return defaults
  }
}

export function writeLocalMirror<T>(storageKey: string, value: T): void {
  try {
    localStorage.setItem(storageKey, JSON.stringify(value))
  } catch {
    // A full or disabled localStorage never blocks the UI — the value
    // still reaches the server via the debounced PUT either way.
  }
}

/** KAN-946 — removes every local mirror of this user whose name starts with
 * `prefix` (the global grid reset); a blocked localStorage is no failure here either. */
export function clearLocalMirrors(prefix: string, userId: string): void {
  removeKeys((key) => key.startsWith(prefix) && key.endsWith(userMirrorKey('', userId)))
}

/** KAN-1655 — the mirrors written before a key named its user: nobody can say whose they are, so they go. */
export function removeMirrorsOfNobody(): void {
  removeKeys((key) => key.startsWith(MIRROR_PREFIX) && key !== UI_PREFERENCES_STORAGE_KEY && !key.includes('@'))
}

function removeKeys(which: (key: string) => boolean): void {
  try {
    const keys: string[] = []
    for (let i = 0; i < localStorage.length; i++) {
      const key = localStorage.key(i)
      if (key !== null && which(key)) keys.push(key)
    }
    for (const key of keys) localStorage.removeItem(key)
  } catch {
    // nothing to clear where nothing could be stored
  }
}
