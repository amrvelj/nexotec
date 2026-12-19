import { useMemo, useState } from 'react'
import { offeredPredicates, type FilterFieldDef, type FilterPredicate, type SavedView, type SortSpec } from '@nexotec/ui-kit'
import { useGridPreferences } from '../../../../hooks/useGridPreferences'
import { useSavedViews } from '../../../../hooks/useSavedViews'
import { useSortInUrl } from '../../../../hooks/useSortInUrl'
import { useSearchParamsPatch } from '../../../../shared/useSearchParamsPatch'

/** A tab's own names: its saved views' and layout's key, and its two URL parameters — the tabs
 * share the detail page's URL, so each carries its filters and sort under its own (ADR-056). */
export interface TabGridKeys {
  gridKey: string
  filtersParam: string
  sortParam: string
}

// A tab opens in the order its host reads the rows in.
const NO_SORT: SortSpec[] = []

/** The predicates as the URL carries them (JSON); a hand-edited or cut URL opens with none. */
function parseFiltersParam(raw: string | null): FilterPredicate[] {
  if (!raw) return []
  try {
    const parsed: unknown = JSON.parse(raw)
    return Array.isArray(parsed) ? (parsed as FilterPredicate[]) : []
  } catch {
    return []
  }
}

/**
 * KAN-1106 — the state of a Contact 360 collection tab read whole (ADR-338): the sort in the URL
 * and the user's preference (ADR-158, `useSortInUrl`), the filters in the URL, narrowed to the
 * fields the tab offers (ADR-102), and its saved views (ADR-058). `control` is what the tab hands
 * its one `ViewsAndFilters` beside its `fields` and `narrowPredicates`; a saved view is applied the
 * moment it is saved (KAN-1181). The tab filters and sorts its rows with these itself.
 */
export function useBrowserTabGrid(keys: TabGridKeys, fields: FilterFieldDef[], allViewName: string) {
  const savedViews = useSavedViews(keys.gridKey)
  const [appliedViewId, setAppliedViewId] = useState<string | null>(null)
  const [searchParams, patchUrl] = useSearchParamsPatch()
  const gridPrefs = useGridPreferences(keys.gridKey, { sort: NO_SORT })
  const [sort, setSort] = useSortInUrl(gridPrefs, keys.sortParam)
  const raw = searchParams.get(keys.filtersParam)
  const predicates = useMemo(() => offeredPredicates(parseFiltersParam(raw), fields), [raw, fields])
  const setPredicates = (next: FilterPredicate[]) => patchUrl({ [keys.filtersParam]: next.length > 0 ? JSON.stringify(next) : null })
  const applyView = (view: SavedView) => {
    setAppliedViewId(view.id)
    if (view.snapshot.sort) setSort(view.snapshot.sort)
    setPredicates(view.snapshot.filters ?? [])
  }
  const currentViewName = (appliedViewId && savedViews.views.find((view) => view.id === appliedViewId)?.name) || allViewName
  return {
    sort,
    setSort,
    predicates,
    control: {
      currentViewName,
      views: savedViews.views,
      onApplyView: applyView,
      onSaveCurrentAsView: (name: string) => setAppliedViewId(savedViews.saveView(name, { sort, filters: predicates })),
      onDeleteView: savedViews.deleteView,
      onSetDefaultView: savedViews.setDefaultView,
      predicates,
      onPredicatesChange: (next: FilterPredicate[]) => {
        setPredicates(next)
        setAppliedViewId(null)
      },
      onResetFilters: () => {
        setPredicates([])
        setAppliedViewId(null)
      },
    },
  }
}
