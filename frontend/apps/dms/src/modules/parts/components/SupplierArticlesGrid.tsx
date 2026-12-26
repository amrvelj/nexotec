import { useEffect, useMemo, useState } from 'react'
import { Button } from '@mantine/core'
import { useDebouncedValue } from '@mantine/hooks'
import { useInfiniteQuery, useQuery } from '@tanstack/react-query'
import { Cog } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Link, useNavigate } from 'react-router-dom'
import {
  type ColumnRegistryEntry,
  DataGrid,
  defaultColumnLayout,
  FilterEditor,
  type FilterPredicate,
  GridFilterPanel,
  gridFilterChips,
  GridToolbar,
  type GridToolbarView,
  offeredPredicates,
  type SavedView,
  type SortSpec,
  sortSpecToQueryParam,
  toggleColumnVisibility,
} from '@nexotec/ui-kit'
import { api } from '../../../api/client'
import type { GridSchemaRead, PartsArticlePage, PartsArticleSummary } from '../../../api/types'
import { useAuth } from '../../../auth/AuthContext'
import { useCanWrite } from '../../../auth/useCanWrite'
import { useGridToolbarLabels } from '../../../hooks/useGridToolbarLabels'
import { useFilterEditorLabels } from '../../../hooks/useFilterEditorLabels'
import { useGridFilterPanelLabels, useGridSortedByLabel, useHeadingFilterLabels } from '../../../hooks/useGridFilterLabels'
import { useDataGridLabels } from '../../../hooks/useDataGridLabels'
import { useRowMenuLinkLabels } from '../../../hooks/useRowMenuLinkLabels'
import { useGridPreferences } from '../../../hooks/useGridPreferences'
import { useSavedViews } from '../../../hooks/useSavedViews'
import { useSortInUrl } from '../../../hooks/useSortInUrl'
import { useSearchParamsPatch } from '../../../shared/useSearchParamsPatch'
import { useUiPreferencesContext } from '../../../hooks/UiPreferencesContext'
import { useViewsAndFiltersLabels } from '../../../hooks/useViewsAndFiltersLabels'
import { sortableFieldsOf } from '../../../shared/gridSchema'
import { applyArticleFilters, articleHref, buildArticleFilterFields } from '../partsOptions'
import { articleChangesOnItsPage, articleColumnRegistry, useArticleColumns } from './articleColumns'
import { buildArticleRowMenu } from './articleRowMenu'
import { parseFiltersParam } from '../../../shared/filtersParam'

const GRID_KEY = 'parts.supplier.articles'
const DEFAULT_SORT: SortSpec[] = [{ field: 'number', direction: 'asc' }]

/**
 * T15 «Artikel» (KAN-963; section 3.2): the articles with a number of this supplier. A collection
 * tab is the same data grid as a list (UI/UX Specification, «Overviews — The Data Grid»): T2's
 * columns and Columns panel, the server's search, sorted on the server over the served grid schema
 * (ADR-179), read page by page, search and sort in the URL (ADR-056), layout and density the
 * user's; each row opens its article, its row menu is T2's (ADR-061). Its filters are T2's, from the
 * same served schema and sent the same way (KAN-1070); the filters sit in the URL as `articlesFilters`, beside the
 * tab's search and sort.
 *
 * KAN-1207 (UIR-04): on the toolbar line, as T2 — «Alle» with the supplier's articles, the user's own views, the
 * search, «Filter» (and every filterable heading's editor), «Ansicht» (row height, columns), refresh.
 */
export function SupplierArticlesGrid({ contactId }: { contactId: string }) {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const { activeDealership, entitlements } = useAuth()
  const dealershipId = activeDealership?.id ?? ''
  const base = `/dealerships/${dealershipId}/parts/articles`
  const canWrite = useCanWrite('parts_articles')
  const shelfModule = entitlements.includes('parts')
  const labels = useDataGridLabels()
  const rowMenuLinkLabels = useRowMenuLinkLabels()
  const toolbarLabels = useGridToolbarLabels()
  const conditionLabels = useViewsAndFiltersLabels().filters
  const editorLabels = useFilterEditorLabels()
  const filterPanelLabels = useGridFilterPanelLabels()
  const headingFilterLabels = useHeadingFilterLabels()
  const sortedBy = useGridSortedByLabel()
  const savedViews = useSavedViews(GRID_KEY)
  const [appliedViewId, setAppliedViewId] = useState<string | null>(null)
  const { density, setDensity } = useUiPreferencesContext()
  // The search is the server's (decision 141), in the URL beside the tab (ADR-056).
  // KAN-1107: every URL write patches the params; several in one handler compose.
  const [searchParams, patchUrl] = useSearchParamsPatch()
  const [query, setQuery] = useState(() => searchParams.get('articlesQ') ?? '')
  const [debouncedQuery] = useDebouncedValue(query, 250)
  useEffect(() => {
    patchUrl({ articlesQ: debouncedQuery || null })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [debouncedQuery])
  const gridPrefs = useGridPreferences(GRID_KEY, { sort: DEFAULT_SORT })
  const [urlSort, setSort] = useSortInUrl(gridPrefs, 'articlesSort')

  const { data: gridSchema, isError: schemaFailed, refetch: refetchSchema } = useQuery({
    queryKey: ['grid-schema', 'parts-articles', dealershipId],
    queryFn: () => api.get<GridSchemaRead>(`${base}/grid-schema`),
    staleTime: Infinity,
    enabled: dealershipId !== '',
  })
  const sortableFields = useMemo(() => sortableFieldsOf(gridSchema), [gridSchema])
  // A sort the schema does not offer is narrowed away, never sent.
  const sort = urlSort.filter((s) => sortableFields.has(s.field))
  const filterFields = useMemo(() => buildArticleFilterFields(t, gridSchema), [t, gridSchema])
  // A predicate from the URL or a saved view that this grid does not send is neither sent nor shown (ADR-102).
  const filtersParam = searchParams.get('articlesFilters')
  const predicates = useMemo(() => offeredPredicates(parseFiltersParam(filtersParam), filterFields), [filtersParam, filterFields])
  const setPredicates = (next: FilterPredicate[]) => patchUrl({ articlesFilters: next.length > 0 ? JSON.stringify(next) : null })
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
    if (view.snapshot.columnLayout) gridPrefs.setColumnLayout(view.snapshot.columnLayout)
    setPredicates(view.snapshot.filters ?? [])
  }
  const columns = useArticleColumns()
  const columnRegistry: ColumnRegistryEntry[] = useMemo(() => articleColumnRegistry(columns, gridSchema), [columns, gridSchema])
  const columnLayout = useMemo(() => gridPrefs.columnLayout ?? defaultColumnLayout(columnRegistry), [gridPrefs.columnLayout, columnRegistry])

  const sortParam = sortSpecToQueryParam(sort)
  const { data, fetchNextPage, hasNextPage, isFetchingNextPage, isLoading, isError, refetch, isRefetching } = useInfiniteQuery({
    queryKey: ['parts-articles', dealershipId, GRID_KEY, contactId, sortParam, debouncedQuery, predicates],
    queryFn: ({ pageParam }: { pageParam: string | null }) => {
      const params = new URLSearchParams({ supplierContactId: contactId, limit: '50' })
      if (sortParam) params.set('sort', sortParam)
      if (debouncedQuery) params.set('q', debouncedQuery)
      applyArticleFilters(params, predicates, filterFields)
      if (pageParam) params.set('cursor', pageParam)
      return api.get<PartsArticlePage>(`${base}?${params.toString()}`)
    },
    initialPageParam: null as string | null,
    getNextPageParam: (lastPage) => lastPage.nextCursor,
    enabled: gridSchema !== undefined && contactId !== '',
  })
  const rows = useMemo(() => data?.pages.flatMap((page) => page.items) ?? [], [data])
  const isFiltered = debouncedQuery !== '' || predicates.length > 0

  // «Alle» counts the supplier's articles, whatever the search or the filters: the total of the last read
  // neither narrowed, kept while a narrowed one shows — no read of its own (a count read would store rows).
  const [allCount, setAllCount] = useState<{ count: number; isEstimate: boolean } | null>(null)
  const firstPage = data?.pages[0]
  useEffect(() => {
    if (!isFiltered && firstPage && typeof firstPage.total === 'number') {
      setAllCount({ count: firstPage.total, isEstimate: firstPage.totalIsEstimate ?? false })
    }
  }, [isFiltered, firstPage])

  // ADR-102: an own view the grid narrowed is no tab's.
  const appliedView = savedViews.views.find((v) => v.id === appliedViewId)
  const ownViewId =
    appliedView && offeredPredicates(appliedView.snapshot.filters ?? [], filterFields).length === (appliedView.snapshot.filters ?? []).length
      ? appliedView.id
      : null
  const toolbarViews: GridToolbarView[] = [
    { id: 'all', label: t('parts.supplier.views.all'), count: allCount?.count ?? null, countIsEstimate: allCount?.isEstimate ?? false },
    ...savedViews.views.map((own) => ({ id: own.id, label: own.name, own: true, isDefault: own.isDefault })),
  ]
  const selectView = (id: string) => {
    if (id === 'all') {
      clearFilters()
      return
    }
    const own = savedViews.views.find((v) => v.id === id)
    if (own) applyView(own)
  }
  /** The one filter editor (ADR-377 (2)) for a field, as a heading's sign and «Filter» open it. */
  const renderEditor = (fieldId: string, nav: { onClose: () => void; onBack?: () => void }) => {
    const field = filterFields.find((f) => f.id === fieldId)
    if (!field) return null
    const shown = !columnLayout.hidden.includes(fieldId) && columns.some((c) => c.id === fieldId)
    const entry = columnRegistry.find((e) => e.id === fieldId)
    return (
      <FilterEditor
        field={field}
        predicate={predicates.find((p) => p.fieldId === fieldId)}
        onChange={(next) => setFieldFilter(fieldId, next)}
        sort={
          shown && sortableFields.has(fieldId)
            ? { direction: sort[0]?.field === fieldId ? sort[0].direction : null, onSort: (direction) => setSort([{ field: fieldId, direction }]) }
            : undefined
        }
        onHide={
          shown && entry && !entry.locked
            ? () => {
                gridPrefs.setColumnLayout(toggleColumnVisibility(columnLayout, fieldId, false, Boolean(entry.auto)))
                nav.onClose()
              }
            : undefined
        }
        onClose={nav.onClose}
        onBack={nav.onBack}
        labels={editorLabels}
      />
    )
  }
  const toolbar = (
    <GridToolbar
      views={toolbarViews}
      activeViewId={appliedViewId ? ownViewId : predicates.length === 0 ? 'all' : null}
      onSelectView={selectView}
      ownViews={{
        onSave: (name) => setAppliedViewId(savedViews.saveView(name, { sort, columnLayout: gridPrefs.columnLayout ?? undefined, filters: predicates })),
        onSetDefault: savedViews.setDefaultView,
        onDelete: (id) => {
          savedViews.deleteView(id)
          if (appliedViewId === id) setAppliedViewId(null)
        },
      }}
      search={{ value: query, onChange: setQuery, placeholder: t('parts.articles.searchPlaceholder') }}
      filter={{
        count: predicates.length,
        chips: gridFilterChips(predicates, filterFields, conditionLabels, (fieldId) => setFieldFilter(fieldId, null)),
        onClearAll: clearFilters,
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
      onRefresh={() => void refetch()}
      refreshing={isRefetching}
      labels={toolbarLabels}
    />
  )

  return (
    <>
      <DataGrid<PartsArticleSummary>
        ariaLabel={t('parts.supplier.tabs.articles')}
        columns={columns}
        rows={rows}
        getRowId={(row) => row.id}
        sort={sort}
        onSortChange={setSort}
        sortableFields={sortableFields}
        density={density}
        rowHref={(row) => articleHref(row.id)}
        rowMenuLinkLabels={rowMenuLinkLabels}
        linkComponent={Link}
        rowActions={(row) =>
          buildArticleRowMenu(t, row, {
            onOpen: () => navigate(articleHref(row.id)),
            ...articleChangesOnItsPage(navigate, row.id, { canWrite, shelfModule }),
          })
        }
        loading={!schemaFailed && (isLoading || gridSchema === undefined)}
        refetching={isRefetching && !isLoading}
        fetchingNextPage={isFetchingNextPage}
        hasNextPage={Boolean(hasNextPage)}
        onLoadMore={() => fetchNextPage()}
        error={isError || schemaFailed ? t('parts.supplier.articlesError') : null}
        onRetry={() => (schemaFailed ? void refetchSchema() : void refetch())}
        total={data?.pages[0]?.total ?? null}
        totalIsEstimate={data?.pages[0]?.totalIsEstimate ?? false}
        isFiltered={isFiltered}
        columnLayout={columnLayout}
        onColumnLayoutChange={gridPrefs.setColumnLayout}
        labels={{ ...labels, sortedBy }}
        toolbar={toolbar}
        headingFilters={{
          columnIds: new Set(filterFields.map((f) => f.id)),
          filteredIds: new Set(predicates.map((p) => p.fieldId)),
          renderEditor: (columnId, onClose) => renderEditor(columnId, { onClose }),
          labels: headingFilterLabels,
        }}
        emptyState={{ icon: <Cog size={24} />, title: t('parts.supplier.noArticles'), description: t('parts.supplier.noArticlesHint') }}
        emptyFilteredState={{
          icon: <Cog size={24} />,
          title: t('parts.articles.emptyFilteredState.title'),
          description: t('parts.articles.emptyFilteredState.description'),
          action: (
            <Button
              variant="default"
              onClick={() => {
                setQuery('')
                clearFilters()
              }}
            >
              {t('parts.articles.emptyFilteredState.action')}
            </Button>
          ),
        }}
      />
    </>
  )
}
