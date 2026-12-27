import { useMemo, useState, type ReactNode } from 'react'
import {
  FilterEditor,
  gridFilterChips,
  GridToolbar,
  type FilterFieldDef,
  type FilterPredicate,
  type GridToolbarView,
  type HeadingFilters,
  type SavedView,
  type SortSpec,
} from '@nexotec/ui-kit'
import { useTranslation } from 'react-i18next'
import { useGridPreferences } from '../../../../shared/grid/useGridPreferences'
import { useSavedViews } from '../../../../shared/grid/useSavedViews'
import { useSortInUrl } from '../../../../shared/grid/useSortInUrl'
import { useGridToolbarLabels } from '../../../../shared/grid/useGridToolbarLabels'
import { useFilterEditorLabels } from '../../../../shared/grid/useFilterEditorLabels'
import { useGridFilterPanelLabels, useHeadingFilterLabels } from '../../../../shared/grid/useGridFilterLabels'
import { useFilterConditionLabels } from '../../../../shared/grid/useFilterConditionLabels'
import { useUiPreferencesContext } from '../../../../shared/UiPreferencesContext'
import { useSearchParamsPatch } from '../../../../shared/useSearchParamsPatch'
import { parseFiltersParam } from '../../../../shared/grid/filtersParam'

/** A tab's own names: its saved views' and layout's key, and its two URL parameters — the tabs
 * share the detail page's URL, so each carries its filters and sort under its own (ADR-056). */
export interface TabGridKeys {
  gridKey: string
  filtersParam: string
  sortParam: string
}

// A tab opens in the order its host reads the rows in.
const NO_SORT: SortSpec[] = []

/** What the tab's toolbar line needs beside the grid's state. */
export interface TabToolbarOptions {
  /** «Filter»'s popover: the tab's own `GridFilterPanel` over its fields, spread with `panelProps`. */
  panel: (close: () => void, fieldId: string | null) => ReactNode
  /** How many rows the tab read — «Alle»'s count; `null` while they load. */
  count: number | null
  /** The host reads the tab's rows again; a tab mounted without a host (a test) refreshes nothing. */
  onRefresh?: () => void
  refreshing?: boolean
  /** The ids of the columns the tab shows, so a field's editor offers to sort by it (a timeline has none). */
  sortableIds?: ReadonlySet<string>
}

/**
 * KAN-1106 — the state of a Contact 360 collection tab read whole (ADR-338): the sort in the URL
 * and the user's preference (ADR-158, `useSortInUrl`), the filters in the URL, narrowed to the
 * fields the tab offers (ADR-102), and its saved views (ADR-058). The tab filters and sorts its rows
 * with these itself.
 *
 * KAN-1207 (UIR-04): the tab is on the kit's toolbar line (ADR-377 (1)) — «Alle» with the tab's count,
 * the user's own views (KAN-1284), «Filter» with its chips, «Ansicht» (row height) and refresh; no search
 * (the tabs never had one). `toolbar(options)` draws it, `headingFilters` puts the one filter editor
 * (ADR-377 (2)) on each filterable column's heading. A saved view is applied the moment it is saved (KAN-1181).
 */
export function useBrowserTabGrid(
  keys: TabGridKeys,
  fields: FilterFieldDef[],
  /** The tab's own narrowing (`offeredPredicates` over its fields, memoised): a stored predicate it does not
   * offer is neither applied nor shown (ADR-102). */
  narrowPredicates: (stored: FilterPredicate[]) => FilterPredicate[],
) {
  const { t } = useTranslation()
  const savedViews = useSavedViews(keys.gridKey)
  const [appliedViewId, setAppliedViewId] = useState<string | null>(null)
  const [searchParams, patchUrl] = useSearchParamsPatch()
  const gridPrefs = useGridPreferences(keys.gridKey, { sort: NO_SORT })
  const [sort, setSort] = useSortInUrl(gridPrefs, keys.sortParam)
  const { density, setDensity } = useUiPreferencesContext()
  const toolbarLabels = useGridToolbarLabels()
  const conditionLabels = useFilterConditionLabels()
  const editorLabels = useFilterEditorLabels()
  const filterPanelLabels = useGridFilterPanelLabels()
  const headingFilterLabels = useHeadingFilterLabels()
  const raw = searchParams.get(keys.filtersParam)
  const predicates = useMemo(() => narrowPredicates(parseFiltersParam(raw)), [raw, narrowPredicates])
  const setPredicates = (next: FilterPredicate[]) => patchUrl({ [keys.filtersParam]: next.length > 0 ? JSON.stringify(next) : null })
  /** A field's one filter (ADR-102) replaced, or dropped with `null`: the view is now the user's own. */
  const setFieldFilter = (fieldId: string, next: FilterPredicate | null) => {
    setPredicates([...predicates.filter((p) => p.fieldId !== fieldId), ...(next ? [next] : [])])
    setAppliedViewId(null)
  }
  const clearFilters = () => {
    setPredicates([])
    setAppliedViewId(null)
  }
  const applyView = (view: SavedView) => {
    setAppliedViewId(view.id)
    if (view.snapshot.sort) setSort(view.snapshot.sort)
    setPredicates(view.snapshot.filters ?? [])
  }
  // An own view the tab narrowed is no tab's (ADR-102 on the line, ADR-404).
  const appliedView = savedViews.views.find((v) => v.id === appliedViewId)
  const ownViewId =
    appliedView && narrowPredicates(appliedView.snapshot.filters ?? []).length === (appliedView.snapshot.filters ?? []).length
      ? appliedView.id
      : null
  const selectView = (id: string) => {
    if (id === 'all') {
      clearFilters()
      return
    }
    const own = savedViews.views.find((v) => v.id === id)
    if (own) applyView(own)
  }

  const renderEditor = (fieldId: string, nav: { onClose: () => void; onBack?: () => void }, sortableIds?: ReadonlySet<string>) => {
    const field = fields.find((f) => f.id === fieldId)
    if (!field) return null
    const sorts = sortableIds?.has(fieldId) ?? false
    return (
      <FilterEditor
        field={field}
        predicate={predicates.find((p) => p.fieldId === fieldId)}
        onChange={(next) => setFieldFilter(fieldId, next)}
        sort={sorts ? { direction: sort[0]?.field === fieldId ? sort[0].direction : null, onSort: (direction) => setSort([{ field: fieldId, direction }]) } : undefined}
        onClose={nav.onClose}
        onBack={nav.onBack}
        labels={editorLabels}
      />
    )
  }

  const toolbar = (options: TabToolbarOptions): ReactNode => {
    const views: GridToolbarView[] = [
      { id: 'all', label: t('contactDetail.views.all'), count: options.count },
      ...savedViews.views.map((own) => ({ id: own.id, label: own.name, own: true, isDefault: own.isDefault })),
    ]
    return (
      <GridToolbar
        views={views}
        activeViewId={appliedViewId ? ownViewId : predicates.length === 0 ? 'all' : null}
        onSelectView={selectView}
        ownViews={{
          onSave: (name) => setAppliedViewId(savedViews.saveView(name, { sort, filters: predicates })),
          onSetDefault: savedViews.setDefaultView,
          onDelete: (id) => {
            savedViews.deleteView(id)
            if (appliedViewId === id) setAppliedViewId(null)
          },
        }}
        filter={{
          count: predicates.length,
          chips: gridFilterChips(predicates, fields, conditionLabels, (fieldId) => setFieldFilter(fieldId, null)),
          onClearAll: clearFilters,
          panel: options.panel,
        }}
        density={density}
        onDensityChange={setDensity}
        onRefresh={options.onRefresh ?? (() => {})}
        refreshing={options.refreshing}
        labels={toolbarLabels}
      />
    )
  }

  /** The one filter editor on each filterable column's heading (ADR-377 (2)); `sortableIds` as for the toolbar. */
  const headingFilters = (sortableIds: ReadonlySet<string>): HeadingFilters => ({
    columnIds: new Set(fields.map((f) => f.id)),
    filteredIds: new Set(predicates.map((p) => p.fieldId)),
    renderEditor: (columnId, onClose) => renderEditor(columnId, { onClose }, sortableIds),
    labels: headingFilterLabels,
  })

  /** What the tab's `GridFilterPanel` takes beside its `fields`, `onClose` and `initialFieldId`. */
  const panelProps = (sortableIds?: ReadonlySet<string>) => ({
    predicates,
    renderEditor: (id: string, nav: { onClose: () => void; onBack?: () => void }) => renderEditor(id, nav, sortableIds),
    labels: filterPanelLabels,
  })

  return { sort, setSort, predicates, clearFilters, toolbar, headingFilters, panelProps }
}
