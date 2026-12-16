/**
 * The pure half of `usePersistedPreference` — reading/writing the
 * localStorage optimistic mirror, framework-free so it's testable without
 * mounting a hook (no `renderHook`/testing-library dependency in this
 * workspace). Extracted from `useUiPreferences.ts`'s own original
 * `readLocalMirror`, which this generalizes to an arbitrary payload shape
 * and storage key instead of the one hardcoded `ui` scope.
 */
/** The `ui` scope's mirror (`useUiPreferences`); i18n also reads it at start
 * to open in the user's last language (KAN-438). */
export const UI_PREFERENCES_STORAGE_KEY = 'dms.preferences.ui'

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

/** KAN-946 — removes every local mirror whose key starts with `prefix` (the
 * global grid reset); a blocked localStorage is no failure here either. */
export function clearLocalMirrors(prefix: string): void {
  try {
    const keys: string[] = []
    for (let i = 0; i < localStorage.length; i++) {
      const key = localStorage.key(i)
      if (key?.startsWith(prefix)) keys.push(key)
    }
    for (const key of keys) localStorage.removeItem(key)
  } catch {
    // nothing to clear where nothing could be stored
  }
}
