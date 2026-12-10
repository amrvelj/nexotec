import { useCallback } from 'react'
import { useLocation, useSearchParams, type Location } from 'react-router-dom'

/** Keys to set (a string) or remove (`null`); every other parameter is kept. */
export type SearchParamsPatch = Record<string, string | null>

// KAN-1107: react-router's functional `setSearchParams` builds on the params of
// the last render, not on the previous call's result, so two writes in one
// handler (a saved view's sort, then its filters) kept only the second. The
// last write is remembered with the location object it was made on; a second
// write before that location re-renders builds on it. The router hands out a
// new location object per navigation and per router (its first location's
// `key` is "default" in every router, so a key would not tell them apart).
let lastWrite: { location: Location; next: URLSearchParams } | null = null

/**
 * The URL's search parameters (ADR-056) and a writer that patches them in
 * place: `patch({ sort: 'name:asc', filters: null })`. Writes replace the
 * history entry; any number of them in one handler compose.
 */
export function useSearchParamsPatch(): [URLSearchParams, (patch: SearchParamsPatch) => void] {
  const [searchParams, setSearchParams] = useSearchParams()
  const location = useLocation()
  const patch = useCallback(
    (changes: SearchParamsPatch) => {
      const base = lastWrite && lastWrite.location === location ? lastWrite.next : searchParams
      const next = new URLSearchParams(base)
      for (const [name, value] of Object.entries(changes)) {
        if (value === null) next.delete(name)
        else next.set(name, value)
      }
      lastWrite = { location, next }
      setSearchParams(next, { replace: true })
    },
    [location, searchParams, setSearchParams],
  )
  return [searchParams, patch]
}
