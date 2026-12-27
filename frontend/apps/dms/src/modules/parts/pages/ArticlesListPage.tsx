import { useEffect, useMemo, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { Button, Group, Stack } from '@mantine/core'
import { useDebouncedValue } from '@mantine/hooks'
import { useInfiniteQuery, useQuery, useQueryClient } from '@tanstack/react-query'
import { Cog, Download, Printer } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import {
  PageTitle,
  type ColumnRegistryEntry,
  DataGrid,
  defaultColumnLayout,
  FilterEditor,
  type FilterPredicate,
  type GridColumnDef,
  GridFilterPanel,
  gridFilterChips,
  GridToolbar,
  type GridToolbarView,
  offeredPredicates,
  resolveColumnLayout,
  type SavedView,
  SelectionBar,
  type SortSpec,
  sortSpecFromQueryParam,
  sortSpecToQueryParam,
  toggleColumnVisibility,
  PrimaryActionButton,
} from '@nexotec/ui-kit'
import { api } from '../../../api/client'
import type {
  GridSchemaRead,
  PartsArticleChipCount,
  PartsArticleChipCounts,
  PartsArticlePage,
  PartsArticleSummary,
} from '../../../api/types'
import { useAuth } from '../../../auth/AuthContext'
import { useCanWrite } from '../../../auth/useCanWrite'
import { ArticleDialog } from '../components/ArticleDialog'
import { articleChangesOnItsPage, articleColumnRegistry, useArticleColumns } from '../components/articleColumns'
import { buildArticleRowMenu } from '../components/articleRowMenu'
import { useDataGridLabels } from '../../../shared/grid/useDataGridLabels'
import { useRowMenuLinkLabels } from '../../../shared/grid/useRowMenuLinkLabels'
import { useGridPreferences } from '../../../shared/grid/useGridPreferences'
import { useSavedViews } from '../../../shared/grid/useSavedViews'
import { useUiPreferencesContext } from '../../../shared/UiPreferencesContext'
import { useFilterConditionLabels } from '../../../shared/grid/useFilterConditionLabels'
import { useGridToolbarLabels } from '../../../shared/grid/useGridToolbarLabels'
import { useFilterEditorLabels } from '../../../shared/grid/useFilterEditorLabels'
import { useGridFilterPanelLabels, useGridSortedByLabel, useHeadingFilterLabels } from '../../../shared/grid/useGridFilterLabels'
import { sortableFieldsOf } from '../../../shared/grid/gridSchema'
import { apiRefusalText } from '../../../shared/apiRefusal'
import { todayLocalIsoDate } from '../../../shared/format'
import { exportRowsToCsv, printRows, type ExportColumn } from '../../../shared/grid/gridExport'
import { ARTICLE_CHIPS, type ArticleChip, applyArticleFilters, articleHref, buildArticleFilterFields } from '../partsOptions'
import { isRefused } from '../../../shared/refusal'
import { useSearchParamsPatch } from '../../../shared/useSearchParamsPatch'
import { parseFiltersParam } from '../../../shared/grid/filtersParam'

const GRID_KEY = 'parts.articles'

// KAN-1076 — the chip's name in the API's counts.
const CHIP_COUNT_KEY: Record<ArticleChip, keyof Omit<PartsArticleChipCounts, 'all'>> = {
  without_stock: 'withoutStock',
  unchecked: 'unchecked',
  list_price_old: 'listPriceOld',
  inactive: 'inactive',
}

// KAN-1207 (UIR-04; ADR-377 (1)): «Alle» and the chips are the toolbar's tabs, one at a time, as today.
const VIEWS = ['all', ...ARTICLE_CHIPS] as const
const isChip = (value: string | null | undefined): value is ArticleChip => (ARTICLE_CHIPS as readonly string[]).includes(value ?? '')
/** A tab's count from the API's chip counts. */
function viewCount(counts: PartsArticleChipCounts | undefined, view: (typeof VIEWS)[number]): PartsArticleChipCount | undefined {
  return counts ? (view === 'all' ? counts.all : counts[CHIP_COUNT_KEY[view]]) : undefined
}
const DEFAULT_SORT: SortSpec[] = [{ field: 'number', direction: 'asc' }]


/**
 * T2 — the articles (KAN-963; slice 2, section 3.1). Server-side search (decision 141), queues,
 * filters, sort and cursor paging over `GET …/parts/articles`, on the list-query layer (ADR-179):
 * the sortable headers, the filter fields and the default visibility are the served schema's
 * (`…/parts/articles/grid-schema`), a column's id is its schema field. Search, queue (`chip`), filter and
 * sort live in the URL (ADR-056). Without count mode and without stock: «Bestand», «Reserviert»,
 * «Frei», «Unter Minimum», «Bestand prüfen», the stock value and the lists come with the shelf
 * (KAN-965, KAN-1007); «Neuer Artikel» with this ticket's next pull request. A row opens the article (T3).
 *
 * KAN-1076: each queue's tab (KAN-1207: the toolbar line) says how many articles it holds (`…/parts/articles/chip-counts`, the
 * Betrieb's whole list whatever the search, as the Sales list's «Alle»), and the selected rows
 * export and print in the columns shown, in their order (D-25, as the contacts list). No column
 * carries a price, so no export does (check 152).
 */
export function ArticlesListPage() {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const canWrite = useCanWrite('parts_articles')
  const [createOpen, setCreateOpen] = useState(false)
  const { activeDealership, entitlements } = useAuth()
  // Starting shelf work is the module Parts' (ADR-258).
  const shelfModule = entitlements.includes('parts')
  const dealershipId = activeDealership?.id ?? ''
  const base = `/dealerships/${dealershipId}/parts/articles`
  const dataGridLabels = useDataGridLabels()
  const rowMenuLinkLabels = useRowMenuLinkLabels()
  const conditionLabels = useFilterConditionLabels()
  const toolbarLabels = useGridToolbarLabels()
  const editorLabels = useFilterEditorLabels()
  const filterPanelLabels = useGridFilterPanelLabels()
  const headingFilterLabels = useHeadingFilterLabels()
  const sortedBy = useGridSortedByLabel()
  const { density, setDensity } = useUiPreferencesContext()
  const gridPrefs = useGridPreferences(GRID_KEY, { sort: DEFAULT_SORT })
  const savedViews = useSavedViews(GRID_KEY)
  // KAN-1107: every URL write patches the params; several in one handler compose.
  const [searchParams, updateUrl] = useSearchParamsPatch()
  const [appliedViewId, setAppliedViewId] = useState<string | null>(null)

  const { data: gridSchema, isError: schemaFailed, error: schemaError, refetch: refetchSchema } = useQuery({
    queryKey: ['grid-schema', 'parts-articles', dealershipId],
    queryFn: () => api.get<GridSchemaRead>(`${base}/grid-schema`),
    staleTime: Infinity,
    enabled: dealershipId !== '',
  })
  const sortableFields = useMemo(() => sortableFieldsOf(gridSchema), [gridSchema])
  const sort = (searchParams.get('sort') ? sortSpecFromQueryParam(searchParams.get('sort')) : gridPrefs.sort).filter((s) =>
    sortableFields.has(s.field),
  )
  const urlPredicates = parseFiltersParam(searchParams.get('filters'))
  const chipParam = searchParams.get('chip')
  const chip = isChip(chipParam) ? chipParam : null

  const setSort = (next: SortSpec[]) => {
    gridPrefs.setSort(next)
    updateUrl({ sort: sortSpecToQueryParam(next) ?? null })
  }
  const setPredicates = (next: FilterPredicate[]) => {
    updateUrl({ filters: next.length > 0 ? JSON.stringify(next) : null })
  }

  const [query, setQuery] = useState(() => searchParams.get('q') ?? '')
  const [debouncedQuery] = useDebouncedValue(query, 250)
  useEffect(() => {
    updateUrl({ q: debouncedQuery || null })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [debouncedQuery])

  const columns = useArticleColumns()

  const filterFields = useMemo(() => buildArticleFilterFields(t, gridSchema), [t, gridSchema])
  const predicates = offeredPredicates(urlPredicates, filterFields)

  const columnRegistry: ColumnRegistryEntry[] = useMemo(() => articleColumnRegistry(columns, gridSchema), [columns, gridSchema])
  const columnLayout = useMemo(
    () => gridPrefs.columnLayout ?? defaultColumnLayout(columnRegistry),
    [gridPrefs.columnLayout, columnRegistry],
  )

  const sortParam = sortSpecToQueryParam(sort)
  const { data, fetchNextPage, hasNextPage, isFetchingNextPage, isLoading, isError, error, refetch, isRefetching } = useInfiniteQuery({
    queryKey: ['parts-articles', dealershipId, GRID_KEY, debouncedQuery, sortParam, predicates, chip],
    queryFn: async ({ pageParam }: { pageParam: string | null }) => {
      const params = new URLSearchParams()
      if (chip) params.set('chip', chip)
      if (debouncedQuery) params.set('q', debouncedQuery)
      if (sortParam) params.set('sort', sortParam)
      applyArticleFilters(params, predicates, filterFields)
      params.set('limit', '50')
      if (pageParam) params.set('cursor', pageParam)
      return api.get<PartsArticlePage>(`${base}?${params.toString()}`)
    },
    initialPageParam: null as string | null,
    getNextPageParam: (lastPage) => lastPage.nextCursor,
    enabled: gridSchema !== undefined,
  })

  const { data: chipCounts, refetch: refetchChipCounts } = useQuery({
    queryKey: ['parts-articles', dealershipId, 'chip-counts'],
    queryFn: () => api.get<PartsArticleChipCounts>(`${base}/chip-counts`),
    enabled: dealershipId !== '',
  })

  const rows = useMemo(() => data?.pages.flatMap((page) => page.items) ?? [], [data])
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set())
  // The export and print: the SELECTED rows in the columns shown, in their order (D-25).
  const visibleColumnIds = useMemo(() => resolveColumnLayout(columnRegistry, columnLayout).visibleOrder, [columnRegistry, columnLayout])
  const exportColumns: ExportColumn<PartsArticleSummary>[] = useMemo(() => {
    const byId = new Map(columns.map((c) => [String(c.id), c]))
    return visibleColumnIds
      .map((id) => byId.get(id))
      .filter((c): c is GridColumnDef<PartsArticleSummary> => Boolean(c))
      .map((c) => ({
        header: typeof c.header === 'string' ? c.header : String(c.id),
        value: (row: PartsArticleSummary) => {
          const raw = c.meta?.exportValue?.(row)
          return raw == null ? '' : String(raw)
        },
      }))
  }, [columns, visibleColumnIds])
  const selectedRows = useMemo(() => rows.filter((row) => selectedIds.has(row.id)), [rows, selectedIds])
  const exportSelection = () => exportRowsToCsv(`articles_${todayLocalIsoDate()}.csv`, exportColumns, selectedRows)
  const printSelection = () => printRows(t('parts.articles.title'), exportColumns, selectedRows)
  const total = data?.pages[0]?.total ?? null
  const totalIsEstimate = data?.pages[0]?.totalIsEstimate ?? false
  const isFiltered = debouncedQuery.length > 0 || predicates.length > 0 || chip !== null

  /** A field's one filter (ADR-102) replaced, or dropped with `null`: the view is now the user's own. */
  const setFieldFilter = (fieldId: string, next: FilterPredicate | null) => {
    setPredicates([...predicates.filter((p) => p.fieldId !== fieldId), ...(next ? [next] : [])])
    setAppliedViewId(null)
  }

  // An own view opens the tab it was saved on (`scope`, ADR-416), else «Alle».
  const applyView = (own: SavedView) => {
    setAppliedViewId(own.id)
    if (own.snapshot.sort) gridPrefs.setSort(own.snapshot.sort)
    if (own.snapshot.columnLayout) gridPrefs.setColumnLayout(own.snapshot.columnLayout)
    updateUrl({
      chip: isChip(own.snapshot.scope) ? own.snapshot.scope : null,
      sort: own.snapshot.sort ? (sortSpecToQueryParam(own.snapshot.sort) ?? null) : null,
      filters: own.snapshot.filters && own.snapshot.filters.length > 0 ? JSON.stringify(own.snapshot.filters) : null,
    })
  }
  // ADR-102: an own view the grid narrowed — a filter it does not offer, or a tab it no longer has — is
  // no tab's.
  const appliedView = savedViews.views.find((v) => v.id === appliedViewId)
  const ownViewId =
    appliedView &&
    (appliedView.snapshot.scope === undefined || isChip(appliedView.snapshot.scope)) &&
    offeredPredicates(appliedView.snapshot.filters ?? [], filterFields).length === (appliedView.snapshot.filters ?? []).length
      ? appliedView.id
      : null
  // KAN-1076: each tab says how many articles it holds (the Betrieb's whole list, whatever the search).
  const toolbarViews: GridToolbarView[] = [
    ...VIEWS.map((v) => {
      const counted = viewCount(chipCounts, v)
      return { id: v, label: t(`parts.articles.views.${v}`), count: counted?.count ?? null, countIsEstimate: counted?.isEstimate ?? false }
    }),
    ...savedViews.views.map((own) => ({ id: own.id, label: own.name, own: true, isDefault: own.isDefault })),
  ]
  const selectView = (id: string) => {
    if (id === 'all' || isChip(id)) {
      setAppliedViewId(null)
      updateUrl({ chip: id === 'all' ? null : id })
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
      activeViewId={appliedViewId ? ownViewId : (chip ?? 'all')}
      onSelectView={selectView}
      ownViews={{
        // The tab it is saved on is part of the view: opened again, it shows these rows (KAN-1181).
        onSave: (name) =>
          setAppliedViewId(
            savedViews.saveView(name, {
              sort,
              columnLayout: gridPrefs.columnLayout ?? undefined,
              filters: predicates,
              ...(chip ? { scope: chip } : {}),
            }),
          ),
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
        onClearAll: () => {
          setPredicates([])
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
      // A refresh reads the tabs' counts again with the list (KAN-1076).
      onRefresh={() => {
        void refetch()
        void refetchChipCounts()
      }}
      refreshing={isRefetching}
      selection={{ count: selectedIds.size, onClear: () => setSelectedIds(new Set()) }}
      labels={toolbarLabels}
    />
  )

  // An action the role may not write is hidden (ADR-104).
  const newArticleButton = canWrite ? (
    <PrimaryActionButton onClick={() => setCreateOpen(true)}>{t('parts.articles.newArticle')}</PrimaryActionButton>
  ) : undefined

  return (
    <Stack gap="md">
      <Group justify="space-between">
        <PageTitle>{t('parts.articles.title')}</PageTitle>
        {newArticleButton}
      </Group>

      {selectedIds.size > 0 ? (
        <SelectionBar
          count={selectedIds.size}
          onClear={() => setSelectedIds(new Set())}
          countLabel={(n) => t('parts.articles.selection.count', { count: n })}
          clearLabel={t('parts.articles.selection.clear')}
          actions={[
            { label: t('parts.articles.selection.export'), icon: <Download size={14} />, onClick: exportSelection },
            { label: t('parts.articles.selection.print'), icon: <Printer size={14} />, onClick: printSelection },
          ]}
        />
      ) : null}

      <DataGrid<PartsArticleSummary>
        columns={columns}
        rows={rows}
        getRowId={(row) => row.id}
        sort={sort}
        onSortChange={setSort}
        sortableFields={sortableFields}
        density={density}
        toolbar={toolbar}
        rowHref={(row) => articleHref(row.id)}
        rowMenuLinkLabels={rowMenuLinkLabels}
        linkComponent={Link}
        // The row menu: what can be done to an article; its actions join with the dialogs.
        rowActions={(row) =>
          buildArticleRowMenu(t, row, {
            onOpen: () => navigate(articleHref(row.id)),
            // Every change opens on the article's page, which holds the article (and its version) it changes.
            ...articleChangesOnItsPage(navigate, row.id, { canWrite, shelfModule }),
          })
        }
        // A failed schema read is said, never an endless skeleton.
        loading={!schemaFailed && (isLoading || gridSchema === undefined)}
        refetching={isRefetching && !isLoading}
        fetchingNextPage={isFetchingNextPage}
        hasNextPage={Boolean(hasNextPage)}
        onLoadMore={() => fetchNextPage()}
        // A refusal (403) is said as the app's refusal, not as a failure, and offers no retry
        // that would be refused again (KAN-1078).
        error={isError || schemaFailed ? apiRefusalText(t, schemaFailed ? schemaError : error, 'parts.articles.loadError') : null}
        onRetry={isRefused(schemaFailed ? schemaError : error) ? undefined : () => (schemaFailed ? void refetchSchema() : void refetch())}
        total={total}
        totalIsEstimate={totalIsEstimate}
        isFiltered={isFiltered}
        selection={{
          selectedIds,
          onSelectionChange: setSelectedIds,
          selectAllLabel: t('common.selectAllLabel'),
          selectRowLabel: (row) => t('common.selectRowLabel', { label: `${row.number} ${row.name}` }),
        }}
        columnLayout={columnLayout}
        onColumnLayoutChange={gridPrefs.setColumnLayout}
        headingFilters={{
          columnIds: new Set(filterFields.map((f) => f.id)),
          filteredIds: new Set(predicates.map((p) => p.fieldId)),
          renderEditor: (columnId, onClose) => renderEditor(columnId, { onClose }),
          labels: headingFilterLabels,
        }}
        labels={{ ...dataGridLabels, sortedBy }}
        emptyState={{
          icon: <Cog size={24} />,
          title: t('parts.articles.emptyState.title'),
          description: t('parts.articles.emptyState.description'),
          action: newArticleButton,
        }}
        emptyFilteredState={{
          icon: <Cog size={24} />,
          title: t('parts.articles.emptyFilteredState.title'),
          description: t('parts.articles.emptyFilteredState.description'),
          action: (
            <Button
              variant="default"
              onClick={() => {
                setQuery('')
                setPredicates([])
                setAppliedViewId(null)
                updateUrl({ chip: null })
              }}
            >
              {t('parts.articles.emptyFilteredState.action')}
            </Button>
          ),
        }}
      />

      <ArticleDialog
        opened={createOpen}
        onClose={() => setCreateOpen(false)}
        onSaved={(article) => {
          setCreateOpen(false)
          void queryClient.invalidateQueries({ queryKey: ['parts-articles'] })
          navigate(articleHref(article.id))
        }}
      />
    </Stack>
  )
}
