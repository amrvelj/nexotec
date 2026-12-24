import { useMemo, useState } from 'react'
import { Alert } from '@mantine/core'
import { useInfiniteQuery, useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Headset, ShieldCheck } from 'lucide-react'
import {
  Badge,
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
  type BadgeTone,
  type FilterPredicate,
  type GridColumnDef,
  type SavedView,
  type SortSpec,
} from '@nexotec/ui-kit'
import { api, ApiError } from '../../api/client'
import type { GridSchemaRead, SupportSessionLogEntry, SupportSessionLogPage } from '../../api/types'
import { useDataGridLabels } from '../../hooks/useDataGridLabels'
import { useGridPreferences } from '../../hooks/useGridPreferences'
import { useSortInUrl } from '../../hooks/useSortInUrl'
import { useSavedViews } from '../../hooks/useSavedViews'
import { useUiPreferencesContext } from '../../hooks/UiPreferencesContext'
import { useViewsAndFiltersLabels } from '../../hooks/useViewsAndFiltersLabels'
import { useGridToolbarLabels } from '../../hooks/useGridToolbarLabels'
import { useFilterEditorLabels } from '../../hooks/useFilterEditorLabels'
import { useGridFilterPanelLabels, useGridSortedByLabel, useHeadingFilterLabels } from '../../hooks/useGridFilterLabels'
import { toSwissLocale, type SupportedLanguage } from '../../i18n'
import { sortableFieldsOf } from '../../shared/gridSchema'
import { useSearchParamsPatch } from '../../shared/useSearchParamsPatch'
import { columnRegistryOf } from '../../utils/columnRegistry'
import { formatDateTime } from '../../utils/format'
import { applySupportSessionFilters, buildSupportSessionFilterFields } from './supportSessionOptions'
import { parseFiltersParam } from '../../shared/filtersParam'

type State = 'running' | 'staff' | 'user' | 'timeout'

const STATE_TONE: Record<State, BadgeTone> = {
  running: 'warning',
  staff: 'slate',
  user: 'slate',
  timeout: 'slate',
}

function stateOf(entry: SupportSessionLogEntry): State {
  return entry.active ? 'running' : (entry.endedBy ?? 'timeout')
}

// The log reads newest first (PR 5's endpoint pages oldest first without a sort).
const NEWEST_FIRST: SortSpec[] = [{ field: 'startedAt', direction: 'desc' }]
/** KAN-1240: the log's sort in the URL (ADR-056), under a key of its own — the platform
 * Users page shows the log in a tab beside its own grid, whose sort is `sort`. */
const SESSION_SORT_PARAM = 'sessionSort'

interface Props {
  gridKey: string
  /** `/dealerships/{id}/support-sessions` or `/platform/support-sessions[?staffUserId=…]`. */
  path: string
  /** The platform-wide view names the Betrieb of each session. */
  showDealership?: boolean
}

/**
 * KAN-221 PR-6 (FR-A-15) — the support-session log: one Betrieb's for its
 * manager, every Betrieb's (or one staff member's) for platform staff. Paged
 * and sorted on the server, newest first by default. Every column sorts there
 * (KAN-947): the state in the order a session passes it (running, ended by
 * staff, by the user, timed out) and the three names as the cells show them,
 * read from their rows when asked, never copied — a sort of the loaded pages
 * alone would misorder the log. KAN-1231: both logs are on the list-query
 * layer — which headers sort and which fields filter are the served schema's
 * (`…/support-sessions/grid-schema`), never named here; a column keeps its id
 * (saved layouts name it) and says its schema field as `sortField`. The filters
 * are in the URL (`sessionFilters`, ADR-056), and so is the sort (`sessionSort`, KAN-1240),
 * with the user's saved grid preference as the fallback.
 */
export function SupportSessionLogGrid({ gridKey, path, showDealership = false }: Props) {
  const { t, i18n } = useTranslation()
  const labels = useDataGridLabels()
  const conditionLabels = useViewsAndFiltersLabels().filters
  const toolbarLabels = useGridToolbarLabels()
  const editorLabels = useFilterEditorLabels()
  const filterPanelLabels = useGridFilterPanelLabels()
  const headingFilterLabels = useHeadingFilterLabels()
  const sortedBy = useGridSortedByLabel()
  const locale = toSwissLocale(i18n.language as SupportedLanguage)
  const { density, setDensity } = useUiPreferencesContext()
  const gridPrefs = useGridPreferences(gridKey, { sort: NEWEST_FIRST })
  const savedViews = useSavedViews(gridKey)
  const [appliedViewId, setAppliedViewId] = useState<string | null>(null)
  const [searchParams, patchUrl] = useSearchParamsPatch()
  const [basePath, baseQuery = ''] = path.split('?')

  // The served registry: which headers sort, which fields filter. The log waits for it, so a
  // filter from a link is neither dropped nor sent unchecked meanwhile.
  const { data: gridSchema, error: schemaError, refetch: refetchSchema } = useQuery({
    queryKey: ['grid-schema', 'support-sessions', basePath],
    queryFn: () => api.get<GridSchemaRead>(`${basePath}/grid-schema`),
    staleTime: Infinity,
    retry: false,
  })
  const sortableFields = useMemo(() => sortableFieldsOf(gridSchema), [gridSchema])
  const [chosenSort, setSort] = useSortInUrl(gridPrefs, SESSION_SORT_PARAM)
  const sort = chosenSort.filter((s) => sortableFields.has(s.field))
  const sortParam = sortSpecToQueryParam(sort) ?? 'startedAt:desc'
  const filterFields = useMemo(() => buildSupportSessionFilterFields(t, gridSchema), [t, gridSchema])
  // KAN-458: a predicate from the URL or a saved view this log does not offer is neither sent nor shown.
  const filtersParam = searchParams.get('sessionFilters')
  const predicates = useMemo(() => offeredPredicates(parseFiltersParam(filtersParam), filterFields), [filtersParam, filterFields])
  const setPredicates = (next: FilterPredicate[]) => patchUrl({ sessionFilters: next.length > 0 ? JSON.stringify(next) : null })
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
    queryKey: ['support-sessions', path, sortParam, predicates],
    queryFn: ({ pageParam }) => {
      const params = new URLSearchParams(baseQuery)
      params.set('sort', sortParam)
      applySupportSessionFilters(params, predicates, filterFields)
      if (pageParam) params.set('cursor', pageParam)
      return api.get<SupportSessionLogPage>(`${basePath}?${params.toString()}`)
    },
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.nextCursor ?? null,
    enabled: gridSchema !== undefined,
    retry: false,
  })
  const rows = useMemo(() => log.data?.pages.flatMap((page) => page.items) ?? [], [log.data])
  // KAN-1207 (UIR-04): the «Alle» tab counts the whole log by a one-row read — never the filters.
  const allCount = useQuery({
    queryKey: ['support-sessions', path, 'view-count'],
    queryFn: () => {
      const params = new URLSearchParams(baseQuery)
      params.set('limit', '1')
      return api.get<SupportSessionLogPage>(`${basePath}?${params.toString()}`)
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

  const columns: GridColumnDef<SupportSessionLogEntry>[] = useMemo(() => {
    const stamp = (value: string | null | undefined) => (value ? formatDateTime(value, locale) : '—')
    return [
      {
        id: 'startedAt',
        header: t('supportSessions.log.columns.startedAt'),
        cell: ({ row }) => formatDateTime(row.original.startedAt, locale),
        meta: { pinned: 'left', locked: true, width: 170, sortField: 'startedAt' },
      },
      {
        id: 'state',
        header: t('supportSessions.log.columns.state'),
        cell: ({ row }) => {
          const state = stateOf(row.original)
          return (
            <Badge tone={STATE_TONE[state]} dot>
              {t(`supportSessions.log.state.${state}`)}
            </Badge>
          )
        },
        meta: { width: 190, sortField: 'state' },
      },
      {
        id: 'staff',
        header: t('supportSessions.log.columns.staff'),
        cell: ({ row }) => row.original.staffName,
        meta: { width: 180, sortField: 'staffName' },
      },
      {
        id: 'user',
        header: t('supportSessions.log.columns.user'),
        cell: ({ row }) => row.original.targetUserName,
        meta: { width: 180, sortField: 'targetUserName' },
      },
      ...(showDealership
        ? [
            {
              id: 'dealership',
              header: t('supportSessions.log.columns.dealership'),
              cell: ({ row }: { row: { original: SupportSessionLogEntry } }) => row.original.dealershipName,
              meta: { width: 200, sortField: 'dealershipName' },
            } satisfies GridColumnDef<SupportSessionLogEntry>,
          ]
        : []),
      {
        id: 'reason',
        header: t('supportSessions.log.columns.reason'),
        cell: ({ row }) => row.original.reason,
        meta: { width: 320, sortField: 'reason' },
      },
      {
        id: 'expiresAt',
        header: t('supportSessions.log.columns.expiresAt'),
        cell: ({ row }) => stamp(row.original.expiresAt),
        meta: { width: 170, sortField: 'expiresAt' },
      },
      {
        id: 'endedAt',
        header: t('supportSessions.log.columns.endedAt'),
        cell: ({ row }) => stamp(row.original.endedAt),
        meta: { width: 170, sortField: 'endedAt' },
      },
    ]
  }, [t, locale, showDealership])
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
      label: t('supportSessions.log.views.all'),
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
  // The log's column ids predate the schema: a column names its field in `meta.sortField`.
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
      <Alert color="yellow" icon={<ShieldCheck size={16} />} title={t('supportSessions.log.forbidden.title')}>
        {t('supportSessions.log.forbidden.body')}
      </Alert>
    )
  }
  return (
    <div style={{ height: '100%', minHeight: 0 }}>
      <DataGrid<SupportSessionLogEntry>
        ariaLabel={t('supportSessions.log.ariaLabel')}
        columns={servedColumns}
        rows={rows}
        getRowId={(row) => row.id}
        sort={sort}
        onSortChange={(next) => setSort(next.length > 0 ? next : NEWEST_FIRST)}
        density={density}
        // A failed schema read is said, never an endless skeleton.
        loading={!schemaFailed && (log.isLoading || gridSchema === undefined)}
        fetchingNextPage={log.isFetchingNextPage}
        hasNextPage={Boolean(log.hasNextPage)}
        onLoadMore={() => void log.fetchNextPage()}
        error={(log.isError || schemaFailed) && !forbidden ? t('supportSessions.log.loadError') : null}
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
        emptyState={{
          icon: <Headset size={24} />,
          title: t('supportSessions.log.empty.title'),
          description: t('supportSessions.log.empty.description'),
        }}
        columnLayout={columnLayout}
        onColumnLayoutChange={gridPrefs.setColumnLayout}
      />
    </div>
  )
}
