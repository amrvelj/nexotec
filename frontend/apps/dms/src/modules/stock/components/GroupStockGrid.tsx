import { useMemo, useState } from 'react'
import { useInfiniteQuery, useQuery } from '@tanstack/react-query'
import { Building2 } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import {
  type ColumnRegistryEntry,
  DataGrid,
  defaultColumnLayout,
  FilterEditor,
  type FilterPredicate,
  GridFilterPanel,
  gridFilterChips,
  GridToolbar,
  offeredPredicates,
  type SavedView,
  type SortSpec,
  sortSpecToQueryParam,
} from '@nexotec/ui-kit'
import { useUiPreferencesContext } from '../../../shared/UiPreferencesContext'
import { useGridPreferences } from '../../../shared/grid/useGridPreferences'
import { useSavedViews } from '../../../shared/grid/useSavedViews'
import { useFilterConditionLabels } from '../../../shared/grid/useFilterConditionLabels'
import { applyGroupStockFilters, buildGroupStockFilterFields } from '../stockOptions'
import { api } from '../../../api/client'
import { toSwissLocale, type SupportedLanguage } from '../../../i18n'
import { buildStockGroupColumns } from '../columns/stockGroupColumns'
import type { GroupStockDealershipList, StockItemGroupPage } from '../../../api/types'
import { useDataGridLabels } from '../../../shared/grid/useDataGridLabels'
import { useGridToolbarLabels } from '../../../shared/grid/useGridToolbarLabels'
import { useFilterEditorLabels } from '../../../shared/grid/useFilterEditorLabels'
import { useGridFilterPanelLabels, useGridSortedByLabel } from '../../../shared/grid/useGridFilterLabels'

interface GroupStockGridProps {
  /** Search and sort are owned by StockListPage, which keeps them in the
   * URL (§ ADR-056) alongside `?scope=group`. */
  query: string
  debouncedQuery: string
  onQueryChange: (query: string) => void
  sort: SortSpec[]
  onSortChange: (sort: SortSpec[]) => void
  /** The URL's `filters`, as stored — this grid narrows them to what it
   * offers (ADR-102) before it sends or shows any. */
  filters: FilterPredicate[]
  onFiltersChange: (filters: FilterPredicate[]) => void
}

/** A stable grid key: renaming it discards every user's layout. Column
 * layout is stored "one per user per grid" (UI/UX Specification,
 * User-Level Preference Persistence), and the group roster is its own grid,
 * so it has its own key, never the own-stock grid's. */
const GROUP_GRID_KEY = 'inventory.stock.group'

/**
 * § ADR-055 — "a different artefact, dressed differently, not a greyed-
 * out version of your own grid." Simpler chrome than the own-stock grid:
 * one filter, the Betrieb (KAN-565: ADR-055's «the dealership as a
 * filter» — «ist» / «ist nicht», the options the group's roster from
 * `/inventory/groups/mine/dealerships`), in «Filter» and the one filter editor on the same toolbar
 * line as the own stock (KAN-1205, UIR-02: «Group stock stays a scope switch on the same grid»),
 * with its own views as tabs, saved under this grid's own key; its predicates live in the URL
 * beside `?scope=group` (ADR-056). No key figures and no «Kundenansicht»: the projection carries no
 * private figure. KAN-357: «Ansicht» holds the column chooser, so every column of the group
 * projection can be put on screen (ADR-060) — its layout persisted per user under its own grid key.
 * Its sort stays in the URL alone (StockListPage).
 *
 * Sort, search and paging are server-side, like the own-stock grid (UI/UX
 * Core Principles; KAN-152) — the group roster can be the whole group's
 * stock, so it is never loaded into one response or filtered here.
 */
export function GroupStockGrid({
  query,
  debouncedQuery,
  onQueryChange,
  sort,
  onSortChange,
  filters,
  onFiltersChange,
}: GroupStockGridProps) {
  const { t, i18n } = useTranslation()
  const dataGridLabels = useDataGridLabels()
  const locale = toSwissLocale(i18n.language as SupportedLanguage)
  const { density, setDensity } = useUiPreferencesContext()
  // Only the column layout is read from here; the sort is the URL's.
  const gridPrefs = useGridPreferences(GROUP_GRID_KEY, { sort: [] })

  const savedViews = useSavedViews(GROUP_GRID_KEY)
  const [appliedViewId, setAppliedViewId] = useState<string | null>(null)

  const sortParam = sortSpecToQueryParam(sort)

  // KAN-565: the Betriebe the filter offers — the listing's own roster.
  const dealershipsQuery = useQuery({
    queryKey: ['stock-items', 'group', 'dealerships'],
    queryFn: () => api.get<GroupStockDealershipList>('/inventory/groups/mine/dealerships'),
  })
  const filterFields = useMemo(
    () => buildGroupStockFilterFields(t, dealershipsQuery.data?.items ?? []),
    [t, dealershipsQuery.data]
  )
  // ADR-102: a predicate from the URL or a saved view this grid does not
  // offer is neither sent nor shown.
  const predicates = useMemo(() => offeredPredicates(filters, filterFields), [filters, filterFields])

  const groupQuery = useInfiniteQuery({
    queryKey: ['stock-items', 'group', debouncedQuery, sortParam, predicates],
    queryFn: async ({ pageParam }: { pageParam: string | null }) => {
      const params = new URLSearchParams()
      if (debouncedQuery) params.set('q', debouncedQuery)
      if (sortParam) params.set('sort', sortParam)
      applyGroupStockFilters(params, predicates)
      params.set('limit', '50')
      if (pageParam) params.set('cursor', pageParam)
      return api.get<StockItemGroupPage>(`/inventory/groups/mine/stock-items?${params.toString()}`)
    },
    initialPageParam: null as string | null,
    getNextPageParam: (lastPage) => lastPage.nextCursor,
  })

  const rows = useMemo(() => groupQuery.data?.pages.flatMap((page) => page.items) ?? [], [groupQuery.data])
  const total = groupQuery.data?.pages[0]?.total ?? null
  const totalIsEstimate = groupQuery.data?.pages[0]?.totalIsEstimate ?? false

  const columns = useMemo(() => buildStockGroupColumns(t, locale), [t, locale])
  const columnRegistry: ColumnRegistryEntry[] = useMemo(
    () =>
      columns.map((c) => ({
        id: String(c.id),
        label: typeof c.header === 'string' ? c.header : String(c.id),
        defaultVisible: c.meta?.defaultVisible ?? true,
        locked: c.meta?.locked,
      })),
    [columns]
  )
  // A user with no saved layout sees the documented default subset, the
  // rest one click away (ADR-060) — as on Contacts. DataGrid without a
  // layout would render every column, defaultVisible ignored.
  const columnLayout = useMemo(
    () => gridPrefs.columnLayout ?? defaultColumnLayout(columnRegistry),
    [gridPrefs.columnLayout, columnRegistry]
  )
  const toolbarLabels = useGridToolbarLabels()
  const editorLabels = useFilterEditorLabels()
  const filterPanelLabels = useGridFilterPanelLabels()
  const sortedBy = useGridSortedByLabel()
  const conditionLabels = useFilterConditionLabels()

  const applyView = (view: SavedView) => {
    setAppliedViewId(view.id)
    if (view.snapshot.sort) onSortChange(view.snapshot.sort)
    if (view.snapshot.columnLayout) gridPrefs.setColumnLayout(view.snapshot.columnLayout)
    onFiltersChange(view.snapshot.filters ?? [])
  }
  // ADR-102: an own view whose filters this grid narrowed is not the one shown — no tab is current.
  const appliedView = savedViews.views.find((v) => v.id === appliedViewId)
  const appliedIntact = appliedView ? offeredPredicates(appliedView.snapshot.filters ?? [], filterFields).length === (appliedView.snapshot.filters ?? []).length : false
  const activeViewId = appliedView ? (appliedIntact ? appliedView.id : null) : predicates.length === 0 ? 'all' : null
  const setFieldFilter = (fieldId: string, next: FilterPredicate | null) => {
    onFiltersChange([...predicates.filter((p) => p.fieldId !== fieldId), ...(next ? [next] : [])])
    setAppliedViewId(null)
  }
  const renderEditor = (fieldId: string, nav: { onClose: () => void; onBack?: () => void }) => {
    const field = filterFields.find((f) => f.id === fieldId)
    if (!field) return null
    return (
      <FilterEditor
        field={field}
        predicate={predicates.find((p) => p.fieldId === fieldId)}
        onChange={(next) => setFieldFilter(fieldId, next)}
        onClose={nav.onClose}
        onBack={nav.onBack}
        labels={editorLabels}
      />
    )
  }

  return (
    <DataGrid
      columns={columns}
      rows={rows}
      getRowId={(row) => row.id}
      sort={sort}
      onSortChange={onSortChange}
      density={density}
      toolbar={
        <GridToolbar
          views={[
            { id: 'all', label: t('stockList.views.all'), count: predicates.length === 0 ? total : null, countIsEstimate: totalIsEstimate },
            ...savedViews.views.map((view) => ({ id: view.id, label: view.name, own: true, isDefault: view.isDefault })),
          ]}
          activeViewId={activeViewId}
          onSelectView={(id) => {
            if (id === 'all') {
              onFiltersChange([])
              setAppliedViewId(null)
              return
            }
            const own = savedViews.views.find((view) => view.id === id)
            if (own) applyView(own)
          }}
          ownViews={{
            onSave: (name) =>
              setAppliedViewId(savedViews.saveView(name, { sort, columnLayout: gridPrefs.columnLayout ?? undefined, filters: predicates })),
            onSetDefault: savedViews.setDefaultView,
            onDelete: (id) => {
              savedViews.deleteView(id)
              if (appliedViewId === id) setAppliedViewId(null)
            },
          }}
          search={{ value: query, onChange: onQueryChange, placeholder: t('stockList.searchPlaceholder') }}
          filter={{
            count: predicates.length,
            chips: gridFilterChips(predicates, filterFields, conditionLabels, (fieldId) => setFieldFilter(fieldId, null)),
            onClearAll: () => {
              onFiltersChange([])
              setAppliedViewId(null)
            },
            panel: (close, fieldId) => (
              <GridFilterPanel
                fields={filterFields}
                predicates={predicates}
                onClose={close}
                initialFieldId={fieldId}
                renderEditor={(id, nav) => renderEditor(id, nav)}
                labels={filterPanelLabels}
              />
            ),
          }}
          density={density}
          onDensityChange={setDensity}
          columns={{ registry: columnRegistry, layout: columnLayout, onLayoutChange: gridPrefs.setColumnLayout }}
          onRefresh={() => void groupQuery.refetch()}
          refreshing={groupQuery.isRefetching}
          labels={toolbarLabels}
        />
      }
      loading={groupQuery.isLoading}
      refetching={groupQuery.isRefetching && !groupQuery.isLoading}
      fetchingNextPage={groupQuery.isFetchingNextPage}
      hasNextPage={Boolean(groupQuery.hasNextPage)}
      onLoadMore={() => groupQuery.fetchNextPage()}
      error={groupQuery.isError ? t('stockList.groupLoadError') : null}
      onRetry={() => groupQuery.refetch()}
      total={total}
      totalIsEstimate={totalIsEstimate}
      isFiltered={debouncedQuery.length > 0 || predicates.length > 0}
      columnLayout={columnLayout}
      onColumnLayoutChange={gridPrefs.setColumnLayout}
      labels={{ ...dataGridLabels, sortedBy }}
      emptyState={{
        icon: <Building2 size={24} />,
        title: t('stockList.emptyState.title'),
        description: t('stockList.emptyState.description'),
      }}
      emptyFilteredState={{
        icon: <Building2 size={24} />,
        title: t('stockList.emptyFilteredState.title'),
        description: t('stockList.emptyFilteredState.description'),
      }}
    />
  )
}
