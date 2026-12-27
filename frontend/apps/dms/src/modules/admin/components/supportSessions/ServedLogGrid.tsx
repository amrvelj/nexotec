import { useMemo, useState, type ReactNode } from 'react'
import { Alert } from '@mantine/core'
import { useInfiniteQuery, useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { ShieldCheck } from 'lucide-react'
import {
  DataGrid,
  defaultColumnLayout,
  FilterEditor,
  GridFilterPanel,
  gridFilterChips,
  GridToolbar,
  type GridToolbarView,
  offeredPredicates,
  sortSpecToQueryParam,
  toggleColumnVisibility,
  type FilterPredicate,
  type GridColumnDef,
  type SavedView,
  type SortSpec,
} from '@nexotec/ui-kit'
import { api, ApiError } from '../../../../api/client'
import type { GridSchemaRead } from '../../../../api/types'
import { useDataGridLabels } from '../../../../shared/grid/useDataGridLabels'
import { useGridPreferences } from '../../../../shared/grid/useGridPreferences'
import { useSortInUrl } from '../../../../shared/grid/useSortInUrl'
import { useSavedViews } from '../../../../shared/grid/useSavedViews'
import { useUiPreferencesContext } from '../../../../shared/UiPreferencesContext'
import { useFilterConditionLabels } from '../../../../shared/grid/useFilterConditionLabels'
import { useGridToolbarLabels } from '../../../../shared/grid/useGridToolbarLabels'
import { useFilterEditorLabels } from '../../../../shared/grid/useFilterEditorLabels'
import { useGridFilterPanelLabels, useGridSortedByLabel, useHeadingFilterLabels } from '../../../../shared/grid/useGridFilterLabels'
import { sortableFieldsOf } from '../../../../shared/grid/gridSchema'
import { useSearchParamsPatch } from '../../../../shared/useSearchParamsPatch'
import { columnRegistryOf } from '../../../../shared/grid/columnRegistry'
import { applySupportSessionFilters, buildSupportSessionFilterFields } from './supportSessionOptions'
import { parseFiltersParam } from '../../../../shared/grid/filtersParam'

/** One page of a log on the list-query layer. */
interface LogPage<Row> {
  items: Row[]
  nextCursor: string | null
  total: number
  totalIsEstimate: boolean
}

export interface ServedLogGridProps<Row> {
  gridKey: string
  /** The log's endpoint, below `/v1`; it serves `…/grid-schema` too. Its query stays on every read. */
  path: string
  /** The first part of the log's query keys. */
  queryName: string
  /** The log's sort and filters in the URL (ADR-056), under keys of its own: a page may show two lists. */
  urlKeys: { sort: string; filters: string }
  newestFirst: SortSpec
  /** The columns; each names its schema field as `meta.sortField`. */
  columns: GridColumnDef<Row>[]
  texts: { all: string; ariaLabel: string; loadError: string; forbiddenTitle: string; forbiddenBody: string }
  emptyState: { icon: ReactNode; title: string; description: string }
}

/**
 * What Nexotec did in a Betrieb, as a log on the toolbar line: the support sessions (KAN-221 PR-6) and
 * «Änderungen durch Nexotec» (KAN-914). Paged, sorted and filtered on the server over the served
 * registry (`…/grid-schema`, ADR-058, KAN-1231): which headers sort and which fields filter are never
 * named here; a column keeps its id (saved layouts name it) and says its schema field as `sortField`.
 * The sort and the filters are in the URL, with the user's saved grid preference as the fallback.
 */
export function ServedLogGrid<Row extends { id: string }>({
  gridKey,
  path,
  queryName,
  urlKeys,
  newestFirst,
  columns,
  texts,
  emptyState,
}: ServedLogGridProps<Row>) {
  const { t } = useTranslation()
  const labels = useDataGridLabels()
  const conditionLabels = useFilterConditionLabels()
  const toolbarLabels = useGridToolbarLabels()
  const editorLabels = useFilterEditorLabels()
  const filterPanelLabels = useGridFilterPanelLabels()
  const headingFilterLabels = useHeadingFilterLabels()
  const sortedBy = useGridSortedByLabel()
  const { density, setDensity } = useUiPreferencesContext()
  const gridPrefs = useGridPreferences(gridKey, { sort: [newestFirst] })
  const savedViews = useSavedViews(gridKey)
  const [appliedViewId, setAppliedViewId] = useState<string | null>(null)
  const [searchParams, patchUrl] = useSearchParamsPatch()
  const [basePath, baseQuery = ''] = path.split('?')

  // The served registry: which headers sort, which fields filter. The log waits for it, so a
  // filter from a link is neither dropped nor sent unchecked meanwhile.
  const { data: gridSchema, error: schemaError, refetch: refetchSchema } = useQuery({
    queryKey: ['grid-schema', queryName, basePath],
    queryFn: () => api.get<GridSchemaRead>(`${basePath}/grid-schema`),
    staleTime: Infinity,
    retry: false,
  })
  const sortableFields = useMemo(() => sortableFieldsOf(gridSchema), [gridSchema])
  const [chosenSort, setSort] = useSortInUrl(gridPrefs, urlKeys.sort)
  const sort = chosenSort.filter((s) => sortableFields.has(s.field))
  const sortParam = sortSpecToQueryParam(sort.length > 0 ? sort : [newestFirst])
  const filterFields = useMemo(() => buildSupportSessionFilterFields(t, gridSchema), [t, gridSchema])
  // KAN-458: a predicate from the URL or a saved view this log does not offer is neither sent nor shown.
  const filtersParam = searchParams.get(urlKeys.filters)
  const predicates = useMemo(() => offeredPredicates(parseFiltersParam(filtersParam), filterFields), [filtersParam, filterFields])
  const setPredicates = (next: FilterPredicate[]) => patchUrl({ [urlKeys.filters]: next.length > 0 ? JSON.stringify(next) : null })
  const applyView = (view: SavedView) => {
    setAppliedViewId(view.id)
    if (view.snapshot.sort) setSort(view.snapshot.sort)
    if (view.snapshot.columnLayout) gridPrefs.setColumnLayout(view.snapshot.columnLayout)
    setPredicates(view.snapshot.filters ?? [])
  }
  /** A field's one filter (ADR-102) replaced, or dropped with `null`: the view is now the user's own. */
  const setFieldFilter = (fieldId: string, next: FilterPredicate | null) => {
    setPredicates([...predicates.filter((p) => p.fieldId !== fieldId), ...(next ? [next] : [])])
    setAppliedViewId(null)
  }

  const log = useInfiniteQuery({
    queryKey: [queryName, path, sortParam, predicates],
    queryFn: ({ pageParam }) => {
      const params = new URLSearchParams(baseQuery)
      if (sortParam) params.set('sort', sortParam)
      applySupportSessionFilters(params, predicates, filterFields)
      if (pageParam) params.set('cursor', pageParam)
      return api.get<LogPage<Row>>(`${basePath}?${params.toString()}`)
    },
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.nextCursor ?? null,
    enabled: gridSchema !== undefined,
    retry: false,
  })
  const rows = useMemo(() => log.data?.pages.flatMap((page) => page.items) ?? [], [log.data])
  // KAN-1207 (UIR-04): the «Alle» tab counts the whole log by a one-row read — never the filters.
  const allCount = useQuery({
    queryKey: [queryName, path, 'view-count'],
    queryFn: () => {
      const params = new URLSearchParams(baseQuery)
      params.set('limit', '1')
      return api.get<LogPage<Row>>(`${basePath}?${params.toString()}`)
    },
    select: (page) => ({ total: page.total, totalIsEstimate: page.totalIsEstimate }),
    // The schema is behind the log's own permission: no count is asked for a log the reader may not see.
    enabled: gridSchema !== undefined,
    retry: false,
  })
  // The schema is behind the same permission as the log: either refusal is the screen's.
  const forbidden =
    (log.error instanceof ApiError && log.error.status === 403) || (schemaError instanceof ApiError && schemaError.status === 403)
  const schemaFailed = schemaError !== null && !forbidden

  // A header sorts when the served registry sorts its field.
  const servedColumns = useMemo(
    () =>
      columns.map((c) => ({
        ...c,
        meta: { ...c.meta, sortField: c.meta?.sortField && sortableFields.has(c.meta.sortField) ? c.meta.sortField : undefined },
      })),
    [columns, sortableFields],
  )
  const columnRegistry = useMemo(() => columnRegistryOf(servedColumns), [servedColumns])
  const columnLayout = useMemo(() => gridPrefs.columnLayout ?? defaultColumnLayout(columnRegistry), [gridPrefs.columnLayout, columnRegistry])

  // The line: one standard tab «Alle», then the user's own views; one the log narrowed is no tab's (ADR-102).
  const appliedView = savedViews.views.find((v) => v.id === appliedViewId)
  const ownViewId =
    appliedView && offeredPredicates(appliedView.snapshot.filters ?? [], filterFields).length === (appliedView.snapshot.filters ?? []).length
      ? appliedView.id
      : null
  const toolbarViews: GridToolbarView[] = [
    {
      id: 'all',
      label: texts.all,
      count: allCount.data?.total ?? null,
      countIsEstimate: allCount.data?.totalIsEstimate ?? false,
    },
    ...savedViews.views.map((own) => ({ id: own.id, label: own.name, own: true, isDefault: own.isDefault })),
  ]
  const selectView = (id: string) => {
    if (id === 'all') {
      setAppliedViewId(null)
      setPredicates([])
      return
    }
    const own = savedViews.views.find((v) => v.id === id)
    if (own) applyView(own)
  }
  // A log's column ids may predate its schema: a column names its field in `meta.sortField`.
  const fieldOfColumn = new Map(columns.filter((c) => c.meta?.sortField).map((c) => [String(c.id), c.meta!.sortField!]))
  /** The one filter editor (ADR-377 (2)) for a field, as a heading's sign and «Filter» open it. */
  const renderEditor = (fieldId: string, nav: { onClose: () => void; onBack?: () => void }) => {
    const field = filterFields.find((f) => f.id === fieldId)
    if (!field) return null
    const columnId = [...fieldOfColumn].find(([, f]) => f === fieldId)?.[0]
    const shown = columnId !== undefined && !columnLayout.hidden.includes(columnId)
    const entry = columnRegistry.find((e) => e.id === columnId)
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
          shown && entry && !entry.locked && columnId
            ? () => {
                gridPrefs.setColumnLayout(toggleColumnVisibility(columnLayout, columnId, false, Boolean(entry.auto)))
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
  const filterFieldIds = new Set(filterFields.map((f) => f.id))
  const filterableColumnIds = new Set([...fieldOfColumn].filter(([, field]) => filterFieldIds.has(field)).map(([column]) => column))
  const filteredColumnIds = new Set([...fieldOfColumn].filter(([, field]) => predicates.some((p) => p.fieldId === field)).map(([column]) => column))

  // No search box: the log's endpoint does not search (the kit's `search` omitted, KAN-1207).
  const toolbar = (
    <GridToolbar
      views={toolbarViews}
      activeViewId={appliedViewId ? ownViewId : predicates.length === 0 ? 'all' : null}
      onSelectView={selectView}
      ownViews={{
        onSave: (name) =>
          setAppliedViewId(savedViews.saveView(name, { sort, columnLayout: gridPrefs.columnLayout ?? undefined, filters: predicates })),
        onSetDefault: savedViews.setDefaultView,
        onDelete: (id) => {
          savedViews.deleteView(id)
          if (appliedViewId === id) setAppliedViewId(null)
        },
      }}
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
      onRefresh={() => {
        void log.refetch()
        void allCount.refetch()
      }}
      refreshing={log.isRefetching || allCount.isRefetching}
      labels={toolbarLabels}
    />
  )

  if (forbidden) {
    return (
      <Alert color="yellow" icon={<ShieldCheck size={16} />} title={texts.forbiddenTitle}>
        {texts.forbiddenBody}
      </Alert>
    )
  }
  return (
    <div style={{ height: '100%', minHeight: 0 }}>
      <DataGrid<Row>
        ariaLabel={texts.ariaLabel}
        columns={servedColumns}
        rows={rows}
        getRowId={(row) => row.id}
        sort={sort}
        onSortChange={(next) => setSort(next.length > 0 ? next : [newestFirst])}
        density={density}
        // A failed schema read is said, never an endless skeleton.
        loading={!schemaFailed && (log.isLoading || gridSchema === undefined)}
        fetchingNextPage={log.isFetchingNextPage}
        hasNextPage={Boolean(log.hasNextPage)}
        onLoadMore={() => void log.fetchNextPage()}
        error={(log.isError || schemaFailed) && !forbidden ? texts.loadError : null}
        onRetry={() => (schemaFailed ? void refetchSchema() : void log.refetch())}
        total={log.data?.pages[0]?.total ?? null}
        totalIsEstimate={log.data?.pages[0]?.totalIsEstimate ?? false}
        isFiltered={predicates.length > 0}
        labels={{ ...labels, sortedBy }}
        toolbar={toolbar}
        headingFilters={{
          columnIds: filterableColumnIds,
          filteredIds: filteredColumnIds,
          renderEditor: (columnId, onClose) => renderEditor(fieldOfColumn.get(columnId) ?? columnId, { onClose }),
          labels: headingFilterLabels,
        }}
        emptyState={emptyState}
        columnLayout={columnLayout}
        onColumnLayoutChange={gridPrefs.setColumnLayout}
      />
    </div>
  )
}
