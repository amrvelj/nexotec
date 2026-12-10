import { useCallback } from 'react'
import { useLocation, useSearchParams } from 'react-router-dom'

/** Keys to set (a string) or remove (`null`); every other parameter is kept. */
export type SearchParamsPatch = Record<string, string | null>

// KAN-1107: react-router's functional `setSearchParams` builds on the params of
// the last render, not on the previous call's result, so two writes in one
// handler (a saved view's sort, then its filters) kept only the second. The
// last write is remembered with the location it was made on; a second write
// before that location re-renders builds on it. Each navigation gets a new
// `location.key`, so a write never builds on one made on another location.
let lastWrite: { key: string; search: string; next: URLSearchParams } | null = null

/**
 * The URL's search parameters (ADR-056) and a writer that patches them in
 * place: `patch({ sort: 'name:asc', filters: null })`. Writes replace the
 * history entry; any number of them in one handler compose.
 */
export function useSearchParamsPatch(): [URLSearchParams, (patch: SearchParamsPatch) => void] {
  const [searchParams, setSearchParams] = useSearchParams()
  const { key, search } = useLocation()
  const patch = useCallback(
    (changes: SearchParamsPatch) => {
      const base = lastWrite && lastWrite.key === key && lastWrite.search === search ? lastWrite.next : searchParams
      const next = new URLSearchParams(base)
      for (const [name, value] of Object.entries(changes)) {
        if (value === null) next.delete(name)
        else next.set(name, value)
      }
      lastWrite = { key, search, next }
      setSearchParams(next, { replace: true })
    },
    [key, search, searchParams, setSearchParams],
  )
  return [searchParams, patch]
}
