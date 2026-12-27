import { useEffect, useMemo, useState } from 'react'
import { Stack, Title } from '@mantine/core'
import { useDebouncedValue } from '@mantine/hooks'
import { useInfiniteQuery, useQuery, useQueryClient } from '@tanstack/react-query'
import { Building2 } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import {
  ConnectionStatusBadge,
  DataGrid,
  GridToolbar,
  type GridToolbarView,
  sortSpecToQueryParam,
  type GridColumnDef,
} from '@nexotec/ui-kit'
import { api } from '../../../api/client'
import { buildConnectionRowMenu } from '../components/connectionRowMenu'
import { ConnectionUsageModal } from '../components/ConnectionUsageModal'
import { ConnectionTestModal, useConnectionTest } from '../components/ConnectionTest'
import { DeleteConnectionModal } from '../components/DeleteConnectionModal'
import { RotateSecretModal } from '../components/RotateSecretModal'
import { translatedConnectionStatusLabel } from '../integrationOptions'
import { useGridPreferences } from '../../../shared/grid/useGridPreferences'
import { useIdempotencyKey } from '../../../shared/useIdempotencyKey'
import { useSavedViews } from '../../../shared/grid/useSavedViews'
import { useSortInUrl } from '../../../shared/grid/useSortInUrl'
import { useSearchParamsPatch } from '../../../shared/useSearchParamsPatch'
import { useGridToolbarLabels } from '../../../shared/grid/useGridToolbarLabels'
import { useUiPreferencesContext } from '../../../shared/UiPreferencesContext'
import { toSwissLocale, type SupportedLanguage } from '../../../i18n'
import { formatDate } from '../../../shared/format'
import type {
  DealershipPage,
  IntegrationConnectionPage,
  IntegrationConnectionRead,
  IntegrationProviderPage,
} from '../../../api/types'
import { useDataGridLabels } from '../../../shared/grid/useDataGridLabels'

const CONNECTIONS_GRID_KEY = 'integrations.platform.connections'
/** KAN-1239: the grid's sort in the URL (ADR-056), under a key of its own. */
const CONNECTIONS_SORT_PARAM = 'connectionsSort'
/** KAN-1244: the grid's search in the URL too (ADR-056), under a key of its own. */
const CONNECTIONS_SEARCH_PARAM = 'connectionsQ'

/**
 * WP-6 PR-7 — platform view: every connection across every tenant
 * (filterable), a `DataGrid`. Composed from app.integration's own connection
 * list joined client-side against the dealership list (for display names) —
 * never a cross-context reach-in on either backend. The fleet-wide catalogue
 * sync board that stood below it was retired by KAN-497 with the full
 * catalogue download it reported on (KAN-485).
 */
const SEARCH_MAX_LENGTH = 200

export function IntegrationPlatformView() {
  const { t, i18n } = useTranslation()
  const dataGridLabels = useDataGridLabels()
  const toolbarLabels = useGridToolbarLabels()
  const locale = toSwissLocale(i18n.language as SupportedLanguage)
  const { density, setDensity } = useUiPreferencesContext()
  const queryClient = useQueryClient()
  const savedViews = useSavedViews(CONNECTIONS_GRID_KEY)

  // Capped at the API's own max page size (100) — a name lookup for
  // display purposes, not a paginated browse; a group with more
  // dealerships than that is out of scope for this first cut (flagged,
  // not silently wrong: a connection whose tenant isn't in this map
  // simply shows its raw tenant id instead of a name).
  const dealershipsQuery = useQuery({
    queryKey: ['dealerships', 'all-for-integrations'],
    queryFn: () => api.get<DealershipPage>('/dealerships?limit=100'),
  })
  const dealershipNameById = useMemo(() => {
    const map = new Map<string, string>()
    for (const d of dealershipsQuery.data?.items ?? []) map.set(d.id, d.legalName)
    return map
  }, [dealershipsQuery.data])

  const providersQuery = useQuery({
    queryKey: ['integrations', 'providers'],
    queryFn: () => api.get<IntegrationProviderPage>('/integrations/providers'),
  })
  // KAN-603 — the provider's name for the delete confirmation and its secret
  // slots for the row menu, so «Secret setzen» reads the same as on the card.
  const providersById = useMemo(
    () => new Map((providersQuery.data?.items ?? []).map((p) => [p.id, p] as const)),
    [providersQuery.data]
  )
  const [deletingFor, setDeletingFor] = useState<IntegrationConnectionRead | null>(null)
  const [usageFor, setUsageFor] = useState<IntegrationConnectionRead | null>(null)
  const [rotatingFor, setRotatingFor] = useState<IntegrationConnectionRead | null>(null)

  // KAN-1244: the search is read from the URL on load and written back as the
  // user types (debounced, replacing the history entry), so a reload or a
  // shared link keeps it (ADR-056).
  const [searchParams, patchUrl] = useSearchParamsPatch()
  const [query, setQuery] = useState(() => searchParams.get(CONNECTIONS_SEARCH_PARAM) ?? '')
  const [debouncedQuery] = useDebouncedValue(query, 250)
  useEffect(() => {
    patchUrl({ [CONNECTIONS_SEARCH_PARAM]: debouncedQuery || null })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [debouncedQuery])
  // KAN-1239: the list is paged by the server, so it is sorted there too
  // (every column, U-10) — never in the browser (ADR-158 is for lists read
  // whole). No sort sends none: the endpoint's default (last changed first).
  const gridPrefs = useGridPreferences(CONNECTIONS_GRID_KEY, { sort: [] })
  const [sort, setSort] = useSortInUrl(gridPrefs, CONNECTIONS_SORT_PARAM)
  const sortParam = sortSpecToQueryParam(sort)
  // KAN-1239: the search runs on the server too (`q`: the name, the
  // provider, the Betrieb), so it finds a connection not loaded yet.
  // The endpoint takes at most 200 characters (`q`'s max_length); a longer paste searches its start
  // rather than failing the grid with a 422.
  const searchTerm = debouncedQuery.trim().slice(0, SEARCH_MAX_LENGTH)

  const connectionsQuery = useInfiniteQuery({
    queryKey: ['integrations', 'connections', 'platform', { sort: sortParam ?? null, q: searchTerm }],
    queryFn: async ({ pageParam }: { pageParam: string | null }) => {
      const params = new URLSearchParams()
      params.set('limit', '100')
      if (sortParam) params.set('sort', sortParam)
      if (searchTerm) params.set('q', searchTerm)
      if (pageParam) params.set('cursor', pageParam)
      return api.get<IntegrationConnectionPage>(`/integrations/connections?${params.toString()}`)
    },
    initialPageParam: null as string | null,
    getNextPageParam: (lastPage) => lastPage.nextCursor,
  })

  const rows = useMemo(
    () => connectionsQuery.data?.pages.flatMap((page) => page.items) ?? [],
    [connectionsQuery.data]
  )
  // KAN-1207 (UIR-04): the «Alle» tab counts every connection by a one-row read, never the search.
  const { data: allCount, refetch: refetchAllCount } = useQuery({
    queryKey: ['integrations', 'connections', 'platform', 'view-count'],
    queryFn: () => api.get<IntegrationConnectionPage>('/integrations/connections?limit=1'),
    select: (page) => ({ total: page.total, totalIsEstimate: page.totalIsEstimate }),
  })
  const [appliedViewId, setAppliedViewId] = useState<string | null>(null)

  const invalidate = () => queryClient.invalidateQueries({ queryKey: ['integrations'] })
  // KAN-266 — as on the dealer view: one key per kind, passed the request,
  // renewed on success. Enable and disable require If-Match. The test's key
  // and its in-flight state live in `useConnectionTest`; the grid has no
  // card, so the test's progress and answer open in a dialog (KAN-918).
  const connectionTest = useConnectionTest(invalidate)
  const [testedName, setTestedName] = useState<string | null>(null)
  const toggleKey = useIdempotencyKey()
  const test = async (connection: IntegrationConnectionRead) => {
    setTestedName(connection.displayName)
    await connectionTest.run(connection)
  }
  const toggleEnabled = async (connection: IntegrationConnectionRead) => {
    const path = `/integrations/connections/${connection.id}/${connection.enabled ? 'disable' : 'enable'}`
    await api.post(path, undefined, { 'If-Match': String(connection.version), ...toggleKey.headers([path]) })
    toggleKey.renew()
    await invalidate()
  }

  const columns: GridColumnDef<IntegrationConnectionRead>[] = useMemo(
    () => [
      {
        id: 'dealership',
        header: t('integrationsList.columns.dealership'),
        cell: ({ row }) =>
          row.original.tenantId
            ? (row.original.tenantLabel ?? dealershipNameById.get(row.original.tenantId) ?? row.original.tenantId)
            : t('integrationsList.platformScoped'),
        // The connection's copy of its Betrieb's name, as it sorts (KAN-1239).
        meta: { sortField: 'dealershipLabel' },
      },
      {
        id: 'displayName',
        header: t('integrationsList.columns.displayName'),
        cell: ({ row }) => row.original.displayName,
        meta: { sortField: 'displayName' },
      },
      {
        id: 'providerCode',
        header: t('integrationsList.columns.provider'),
        cell: ({ row }) => row.original.providerCode,
        meta: { sortField: 'providerCode' },
      },
      {
        id: 'environment',
        header: t('integrationsList.columns.environment'),
        cell: ({ row }) => t(`integrationEnums.environment.${row.original.environment}`, row.original.environment),
        meta: { sortField: 'environment' },
      },
      {
        id: 'status',
        header: t('integrationsList.columns.status'),
        cell: ({ row }) => <ConnectionStatusBadge status={row.original.status} label={translatedConnectionStatusLabel(t, row.original.status)} />,
        meta: { sortField: 'status' },
      },
      {
        id: 'lastVerifiedAt',
        header: t('integrationsList.columns.lastVerified'),
        cell: ({ row }) => (row.original.lastVerifiedAt ? formatDate(row.original.lastVerifiedAt, locale) : '—'),
        meta: { align: 'right', sortField: 'lastVerifiedAt' },
      },
    ],
    [t, locale, dealershipNameById]
  )

  // The line (KAN-1207): one standard tab «Alle», then the user's own views. A view here is a sort: the
  // grid has no filters, and saving one now also applies it (before, a saved view could not be opened).
  const toolbarViews: GridToolbarView[] = [
    { id: 'all', label: t('integrationsList.views.all'), count: allCount?.total ?? null, countIsEstimate: allCount?.totalIsEstimate ?? false },
    ...savedViews.views.map((own) => ({ id: own.id, label: own.name, own: true, isDefault: own.isDefault })),
  ]
  const selectView = (id: string) => {
    const own = savedViews.views.find((v) => v.id === id)
    if (!own) {
      setAppliedViewId(null)
      return
    }
    setAppliedViewId(own.id)
    if (own.snapshot.sort) setSort(own.snapshot.sort)
  }
  const toolbar = (
    <GridToolbar
      views={toolbarViews}
      activeViewId={appliedViewId ?? 'all'}
      onSelectView={selectView}
      ownViews={{
        onSave: (name) => setAppliedViewId(savedViews.saveView(name, { sort, filters: [] })),
        onSetDefault: savedViews.setDefaultView,
        onDelete: (id) => {
          savedViews.deleteView(id)
          if (appliedViewId === id) setAppliedViewId(null)
        },
      }}
      search={{ value: query, onChange: setQuery, placeholder: t('integrationsList.searchPlaceholder') }}
      density={density}
      onDensityChange={setDensity}
      onRefresh={() => {
        void connectionsQuery.refetch()
        void refetchAllCount()
      }}
      refreshing={connectionsQuery.isRefetching}
      labels={toolbarLabels}
    />
  )

  return (
    <Stack gap="xl">
      <Stack gap="md">
        <Title order={3}>{t('integrationsList.platformConnectionsTitle')}</Title>
        <DataGrid<IntegrationConnectionRead>
          columns={columns}
          rows={rows}
          getRowId={(row) => row.id}
          sort={sort}
          onSortChange={setSort}
          density={density}
          loading={connectionsQuery.isLoading}
          fetchingNextPage={connectionsQuery.isFetchingNextPage}
          hasNextPage={Boolean(connectionsQuery.hasNextPage)}
          onLoadMore={() => connectionsQuery.fetchNextPage()}
          error={connectionsQuery.isError ? t('integrationsList.loadError') : null}
          onRetry={() => connectionsQuery.refetch()}
          total={connectionsQuery.data?.pages[0]?.total ?? null}
          totalIsEstimate={connectionsQuery.data?.pages[0]?.totalIsEstimate ?? false}
          toolbar={toolbar}
          isFiltered={searchTerm.length > 0}
          labels={dataGridLabels}
          emptyState={{
            icon: <Building2 size={24} />,
            title: t('integrationsList.emptyState.title'),
            description: t('integrationsList.emptyState.description'),
          }}
          emptyFilteredState={{
            icon: <Building2 size={24} />,
            title: t('integrationsList.emptyFilteredState.title'),
            description: t('integrationsList.emptyFilteredState.description'),
          }}
          rowActions={(row) =>
            buildConnectionRowMenu(t, row, {
              onTest: () => void test(row),
              onViewUsage: () => setUsageFor(row),
              onRotateSecret: () => setRotatingFor(row),
              onToggleEnabled: () => void toggleEnabled(row),
              onDelete: () => setDeletingFor(row),
            }, providersById.get(row.providerId)?.requiredSecretSlots)
          }
        />
      </Stack>
      <ConnectionUsageModal connection={usageFor} onClose={() => setUsageFor(null)} />
      <ConnectionTestModal run={connectionTest} name={testedName} />
      <RotateSecretModal
        connection={rotatingFor}
        requiredSecretSlots={rotatingFor ? providersById.get(rotatingFor.providerId)?.requiredSecretSlots ?? [] : []}
        onClose={() => setRotatingFor(null)}
        onRotated={() => void invalidate()}
      />
      <DeleteConnectionModal
        connection={deletingFor}
        providerName={deletingFor ? providersById.get(deletingFor.providerId)?.displayName ?? deletingFor.providerCode : ''}
        onClose={() => setDeletingFor(null)}
        onDeleted={() => void invalidate()}
      />

    </Stack>
  )
}
