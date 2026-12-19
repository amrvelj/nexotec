import { useMemo, useState } from 'react'
import { Alert, Group, Stack } from '@mantine/core'
import { useInfiniteQuery, useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Headset, ShieldCheck } from 'lucide-react'
import {
  Badge,
  DataGrid,
  defaultColumnLayout,
  offeredPredicates,
  sortSpecToQueryParam,
  ViewsAndFilters,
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
  const viewsAndFiltersLabels = useViewsAndFiltersLabels()
  const locale = toSwissLocale(i18n.language as SupportedLanguage)
  const { density } = useUiPreferencesContext()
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
  const currentViewName = (appliedViewId && savedViews.views.find((v) => v.id === appliedViewId)?.name) || t('supportSessions.log.allView')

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

  if (forbidden) {
    return (
      <Alert color="yellow" icon={<ShieldCheck size={16} />} title={t('supportSessions.log.forbidden.title')}>
        {t('supportSessions.log.forbidden.body')}
      </Alert>
    )
  }
  return (
    <Stack gap="xs" h="100%">
      <Group gap="xs">
        <ViewsAndFilters
          labels={viewsAndFiltersLabels}
          currentViewName={currentViewName}
          views={savedViews.views}
          onApplyView={applyView}
          onSaveCurrentAsView={(name) =>
            setAppliedViewId(savedViews.saveView(name, { sort, columnLayout: gridPrefs.columnLayout ?? undefined, filters: predicates }))
          }
          onDeleteView={savedViews.deleteView}
          onSetDefaultView={savedViews.setDefaultView}
          fields={filterFields}
          narrowPredicates={(stored) => offeredPredicates(stored, filterFields)}
          predicates={predicates}
          onPredicatesChange={(next) => {
            setPredicates(next)
            setAppliedViewId(null)
          }}
          onResetFilters={() => {
            setPredicates([])
            setAppliedViewId(null)
          }}
        />
      </Group>
      <div style={{ flex: 1, minHeight: 0 }}>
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
        labels={labels}
        emptyState={{
          icon: <Headset size={24} />,
          title: t('supportSessions.log.empty.title'),
          description: t('supportSessions.log.empty.description'),
        }}
        columnLayout={columnLayout}
        onColumnLayoutChange={gridPrefs.setColumnLayout}
      />
      </div>
    </Stack>
  )
}
