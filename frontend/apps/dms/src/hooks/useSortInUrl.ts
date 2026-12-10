import { useCallback } from 'react'
import { sortSpecFromQueryParam, sortSpecToQueryParam, type SortSpec } from '@nexotec/ui-kit'
import { useSearchParamsPatch } from '../shared/useSearchParamsPatch'

/**
 * A grid's sort as ADR-056 wants it: in the URL (`?sort=title:asc`, or the
 * grid's own parameter where a screen holds two grids), the shareable unit;
 * the user's grid preference is the fallback when the URL carries none, and
 * every change is stored in both. Every other URL parameter is kept, and a
 * write composes with the screen's other URL writes in the same handler
 * (KAN-1107: a saved view's sort and filters).
 */
export function useSortInUrl(
  gridPrefs: { sort: SortSpec[]; setSort: (sort: SortSpec[]) => void },
  param = 'sort',
): [SortSpec[], (next: SortSpec[]) => void] {
  const [searchParams, patchUrl] = useSearchParamsPatch()
  const raw = searchParams.get(param)
  const sort = raw ? sortSpecFromQueryParam(raw) : gridPrefs.sort
  const { setSort: storeSort } = gridPrefs
  const setSort = useCallback(
    (next: SortSpec[]) => {
      storeSort(next)
      patchUrl({ [param]: sortSpecToQueryParam(next) ?? null })
    },
    [storeSort, patchUrl, param],
  )
  return [sort, setSort]
}
