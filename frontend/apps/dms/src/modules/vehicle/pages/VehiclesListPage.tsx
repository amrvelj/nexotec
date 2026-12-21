import { useEffect, useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Alert, Button, Group, Stack, Title } from '@mantine/core'
import { useDebouncedValue } from '@mantine/hooks'
import { useInfiniteQuery, useQuery } from '@tanstack/react-query'
import { AlertTriangle, Car, Copy, ExternalLink, Info } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import {
  ActionBar,
  ColumnConfigPanel,
  type ColumnRegistryEntry,
  DataGrid,
  defaultColumnLayout,
  type FilterPredicate,
  type GridColumnDef,
  offeredPredicates,
  Picker,
  type SavedView,
  SelectionBar,
  type SortSpec,
  sortSpecFromQueryParam,
  sortSpecToQueryParam,
  useSetBreadcrumb,
  ViewsAndFilters,
  PrimaryActionButton,
  CatalogueMatchBadge,
  VehicleStatusBadge,
} from '@nexotec/ui-kit'
import { useUiPreferencesContext } from '../../../hooks/UiPreferencesContext'
import { useGridPreferences } from '../../../hooks/useGridPreferences'
import { useColumnPanelLabels } from '../../../hooks/useColumnPanelLabels'
import { useViewsAndFiltersLabels } from '../../../hooks/useViewsAndFiltersLabels'
import { useSavedViews } from '../../../hooks/useSavedViews'
import { useSearchParamsPatch } from '../../../shared/useSearchParamsPatch'
import { useAuth } from '../../../auth/AuthContext'
import { useCanWrite } from '../../../auth/useCanWrite'
import { api } from '../../../api/client'
import { toSwissLocale, type SupportedLanguage } from '../../../i18n'
import { VehicleCreateDialog } from '../components/VehicleCreateDialog'
import { buildVehicleRowMenu, vehicleOpenState, type VehicleOpenAction } from '../components/vehicleRowMenu'
import type { GridSchemaRead, VehicleListItem, VehicleSearchResult } from '../../../api/types'
import { formatDate, formatDateOnly, formatKilometres, formatStammnummer } from '../../../utils/format'
import { VIN_LENGTH } from '../../../utils/vin'
import { sortableFieldsOf } from '../../../shared/gridSchema'
import {
  applyVehicleFilters,
  buildVehicleFilterFields,
  joinedValues,
  providerAusstattungText,
  translatedIdentifierKindLabel,
  translatedMatchStatusLabel,
  translatedVehicleStatusLabel,
} from '../vehicleListOptions'
import { useActionBarLabels } from '../../../hooks/useActionBarLabels'
import { useDataGridLabels } from '../../../hooks/useDataGridLabels'
import { useRowMenuLinkLabels } from '../../../hooks/useRowMenuLinkLabels'
import { parseFiltersParam } from '../../../shared/filtersParam'

const GRID_KEY = 'mdm.vehicles.list'
// The endpoint's own order without a sort (`DEFAULT_VEHICLE_SORT`): vehicle
// numbers are allocated in creation order.
const DEFAULT_SORT: SortSpec[] = [{ field: 'vehicleNumber', direction: 'asc' }]


/**
 * FR-V-06/FR-V-16: ONE search box on the vehicle list, and that one box
 * ALSO resolves identifiers. A Kontrollschild, VIN, Stammnummer or
 * vehicle number resolves and the hit is shown ABOVE the grid; anything
 * else filters the grid. There is deliberately no second search field
 * and no separate plate-lookup screen anywhere in this app — see the
 * WP-5 PR-9 commit message for why the prototype's old #/vehicles/lookup
 * nav entry was removed rather than kept alongside this.
 *
 * KAN-461 PR-3 (ADR-179): the grid's columns, default visibility, sortable
 * headers and filter fields are the endpoint's served schema
 * (`GET /vehicle-mdm/grid-schema`). KAN-1168 (Anto, 2026-12-15): the
 * Kontrollschild is a default column that sorts and filters like the others;
 * the search box still resolves an exact plate to its car.
 */
export function VehiclesListPage() {
  const { t, i18n } = useTranslation()
  const locale = toSwissLocale(i18n.language as SupportedLanguage)
  const dataGridLabels = useDataGridLabels()
  const rowMenuLinkLabels = useRowMenuLinkLabels()
  const actionBarLabels = useActionBarLabels()
  const columnPanelLabels = useColumnPanelLabels()
  const viewsAndFiltersLabels = useViewsAndFiltersLabels()
  useSetBreadcrumb([t('shell.nav.masterData'), t('shell.nav.vehicles')])
  const navigate = useNavigate()
  const { density, setDensity } = useUiPreferencesContext()
  const gridPrefs = useGridPreferences(GRID_KEY, { sort: DEFAULT_SORT })
  const savedViews = useSavedViews(GRID_KEY)
  const { entitlements } = useAuth()
  // KAN-198 / D-A-04: valuations are a Sales-module surface.
  const salesEntitled = entitlements.includes('sales')
  // KAN-524: «Zusammenführen mit…» opens Vehicle 360's merge dialog for users who may edit vehicles.
  const canMerge = useCanWrite('vehicle_mdm')

  // KAN-461 PR-3: the grid's served column registry.
  const { data: gridSchema, isError: schemaFailed, refetch: refetchSchema } = useQuery({
    queryKey: ['grid-schema', 'vehicle-mdm'],
    queryFn: () => api.get<GridSchemaRead>('/vehicle-mdm/grid-schema'),
    staleTime: Infinity,
  })
  const sortableFields = useMemo(() => sortableFieldsOf(gridSchema), [gridSchema])

  // § ADR-056 — search, sort and filters live in the URL, as on Contacts and
  // Stock, so a vehicle search can be bookmarked, shared and reloaded. The
  // stored sort is only the fallback when the URL names none.
  // KAN-1107: every URL write patches the params; several in one handler compose
  // (a saved view writes its sort, then its filters).
  const [searchParams, updateUrl] = useSearchParamsPatch()

  const [query, setQuery] = useState(() => searchParams.get('q') ?? '')
  const [debouncedQuery] = useDebouncedValue(query, 250)
  useEffect(() => {
    updateUrl({ q: debouncedQuery || null })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [debouncedQuery])

  const sort: SortSpec[] = searchParams.get('sort') ? sortSpecFromQueryParam(searchParams.get('sort')) : gridPrefs.sort
  const setSort = (next: SortSpec[]) => {
    gridPrefs.setSort(next) // persists as the future default too (U-01/U-09)
    updateUrl({ sort: sortSpecToQueryParam(next) ?? null })
  }
  const urlPredicates = parseFiltersParam(searchParams.get('filters'))
  const setPredicates = (next: FilterPredicate[]) => {
    updateUrl({ filters: next.length > 0 ? JSON.stringify(next) : null })
  }

  const [appliedViewId, setAppliedViewId] = useState<string | null>(null)
  const [createOpen, setCreateOpen] = useState(false)
  // KAN-7 — every other list grid (Contacts already shipped; Sales gets
  // the same fix alongside this one) offers selection + a bulk action.
  // Vehicles had neither, which reads as an omission rather than a
  // decision. Same minimal, honest "copy IDs" action as Contacts' own
  // precedent — proving the contract, not a real export feature this
  // screen doesn't own.
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set())

  // § ADR-058 — the filter fields are the served schema's (KAN-461 PR-3).
  const filterFields = useMemo(() => buildVehicleFilterFields(t, gridSchema), [t, gridSchema])
  // ADR-102: a predicate from the URL or a saved view that this grid does not
  // offer is neither sent nor shown as an active filter.
  const predicates = offeredPredicates(urlPredicates, filterFields)

  // KAN-161 — sorted server-side and loaded page by page by cursor, like
  // every other list grid. A query that resolves as an identifier comes
  // back as one page — the hit or the picker, no grid rows (KAN-82).
  const sortParam = sortSpecToQueryParam(sort)
  const fetchPage = (q: string, cursor: string | null) => {
    const params = new URLSearchParams({ q, limit: '50' })
    if (sortParam) params.set('sort', sortParam)
    applyVehicleFilters(params, predicates, filterFields)
    if (cursor) params.set('cursor', cursor)
    return api.get<VehicleSearchResult>(`/vehicle-mdm/search?${params.toString()}`)
  }
  const searchQuery = useInfiniteQuery({
    queryKey: [GRID_KEY, debouncedQuery, sortParam, predicates],
    queryFn: ({ pageParam }: { pageParam: string | null }) => fetchPage(debouncedQuery, pageParam),
    initialPageParam: null as string | null,
    getNextPageParam: (lastPage) => lastPage.filtered.nextCursor,
    // Filters are read through the schema: wait for it, so a link's
    // predicate is sent, not dropped while the schema loads.
    enabled: gridSchema !== undefined,
  })

  const result = searchQuery.data?.pages[0]

  // KAN-82 — an identifier hit resolves ABOVE the grid, and the grid
  // "stays where it was" (FR-V-06): the hit's own response carries no rows
  // (an unrelated page there misled global search), so the grid reads the
  // list without the search — in the user's sort and filters, the same cache
  // entry as an empty search box. An identifier that matches nothing has
  // neither hit nor picker; its `filtered` page is filtered by that
  // identifier, so a real one shows the no-match state (there is no such
  // car) and a half-typed one still filters.
  const showsHit = Boolean(result && (result.resolved || result.pickerCandidates.length > 0))
  const unfilteredQuery = useInfiniteQuery({
    queryKey: [GRID_KEY, '', sortParam, predicates],
    queryFn: ({ pageParam }: { pageParam: string | null }) => fetchPage('', pageParam),
    initialPageParam: null as string | null,
    getNextPageParam: (lastPage) => lastPage.filtered.nextCursor,
    enabled: showsHit && gridSchema !== undefined,
  })
  const gridQuery = showsHit ? unfilteredQuery : searchQuery
  const gridPage = gridQuery.data?.pages[0]
  const rows = useMemo(() => gridQuery.data?.pages.flatMap((page) => page.filtered.items) ?? [], [gridQuery.data])

  // ADR-060: every field of the served schema is a column. A cell without a
  // value says so (common.notSet).
  const columns: GridColumnDef<VehicleListItem>[] = useMemo(() => {
    const text = (
      id: string,
      header: string,
      pick: (row: VehicleListItem) => string | null | undefined,
      opts: { mono?: boolean; align?: 'right' } = {},
    ): GridColumnDef<VehicleListItem> => ({
      id,
      header,
      cell: ({ row }) => pick(row.original) || <NotSet />,
      meta: { mono: opts.mono, align: opts.align },
    })

    return [
      {
        id: 'vehicleNumber',
        header: t('vehiclesList.columns.vehicleNumber'),
        cell: ({ row }) => row.original.vehicleNumber,
        meta: { pinned: 'left', mono: true, locked: true },
      },
      // KAN-1168: the car's current Kontrollschild in the caller's group's register.
      text('plate', t('vehiclesList.columns.plate'), (row) => row.plate, { mono: true }),
      {
        id: 'vin',
        header: t('vehiclesList.columns.vin'),
        cell: ({ row }) => row.original.vin,
        meta: { mono: true, fitChars: VIN_LENGTH },
      },
      text('make', t('vehiclesList.columns.make'), (row) => row.make),
      text('model', t('vehiclesList.columns.model'), (row) => row.model),
      text('variant', t('vehiclesList.columns.variant'), (row) => row.variant),
      // A first registration names a calendar day (KAN-333).
      text(
        'firstRegistrationDate',
        t('vehiclesList.columns.firstRegistrationDate'),
        (row) => (row.firstRegistrationDate ? formatDateOnly(row.firstRegistrationDate, locale) : null),
        { align: 'right' },
      ),
      text('mileage', t('vehiclesList.columns.mileage'), (row) => (row.mileage != null ? formatKilometres(row.mileage) : null), {
        align: 'right',
      }),
      {
        id: 'vehicleStatus',
        header: t('vehiclesList.columns.status'),
        cell: ({ row }) => (
          <VehicleStatusBadge
            status={row.original.vehicleStatus}
            label={translatedVehicleStatusLabel(t, row.original.vehicleStatus)}
          />
        ),
      },
      // --- every other field, hidden by default (the schema's defaultVisible).
      text('stammnummer', t('vehiclesList.columns.stammnummer'), (row) =>
        row.stammnummer ? formatStammnummer(row.stammnummer) : null,
      ),
      text('typeApprovalNumber', t('vehiclesList.columns.typeApprovalNumber'), (row) => row.typeApprovalNumber, { mono: true }),
      {
        id: 'catalogueMatchStatus',
        header: t('vehiclesList.columns.matchStatus'),
        cell: ({ row }) => (
          <CatalogueMatchBadge
            status={row.original.catalogueMatchStatus}
            label={translatedMatchStatusLabel(t, row.original.catalogueMatchStatus)}
          />
        ),
      },
      text('identifierKind', t('vehiclesList.columns.identifierKind'), (row) => translatedIdentifierKindLabel(t, row.identifierKind)),
      text('ausstattungCodes', t('vehiclesList.columns.ausstattungCodes'), (row) => joinedValues(row.ausstattungCodes), { mono: true }),
      text('extras', t('vehiclesList.columns.extras'), (row) => joinedValues(row.extras)),
      text('eigenschaften', t('vehiclesList.columns.eigenschaften'), (row) => joinedValues(row.eigenschaften)),
      // ADR-044: the provider's text as delivered, in the UI language where it has one.
      text('providerAusstattung', t('vehiclesList.columns.providerAusstattung'), (row) =>
        providerAusstattungText(row.providerAusstattung, i18n.language),
      ),
      text('createdAt', t('vehiclesList.columns.createdAt'), (row) => formatDate(row.createdAt, locale), { align: 'right' }),
      text('updatedAt', t('vehiclesList.columns.updatedAt'), (row) => formatDate(row.updatedAt, locale), { align: 'right' }),
    ]
  }, [t, i18n.language, locale])

  // KAN-461 PR-3 (ADR-179): which columns show by default is the endpoint's
  // served registry — no hand list here.
  const defaultVisible = useMemo(
    () => new Map((gridSchema?.fields ?? []).map((f) => [f.field, f.defaultVisible])),
    [gridSchema]
  )
  const columnRegistry: ColumnRegistryEntry[] = useMemo(
    () =>
      columns.map((c) => ({
        id: String(c.id),
        label: typeof c.header === 'string' ? c.header : String(c.id),
        defaultVisible: defaultVisible.get(String(c.id)) ?? false,
        locked: c.meta?.locked,
      })),
    [columns, defaultVisible]
  )
  // The effective layout: the user's saved one, or the schema's default —
  // DataGrid and the Columns panel read the SAME value (ADR-060, ADR-092).
  const columnLayout = useMemo(
    () => gridPrefs.columnLayout ?? defaultColumnLayout(columnRegistry),
    [gridPrefs.columnLayout, columnRegistry]
  )

  const isFiltered = (debouncedQuery.length > 0 && !showsHit) || predicates.length > 0
  const currentViewName =
    (appliedViewId && savedViews.views.find((v) => v.id === appliedViewId)?.name) || t('vehiclesList.allVehiclesView')

  const applyView = (view: SavedView) => {
    setAppliedViewId(view.id)
    if (view.snapshot.sort) setSort(view.snapshot.sort)
    if (view.snapshot.columnLayout) gridPrefs.setColumnLayout(view.snapshot.columnLayout)
    if (view.snapshot.filters) setPredicates(view.snapshot.filters)
  }

  const refetchAll = () => {
    if (schemaFailed) {
      void refetchSchema()
      return
    }
    void searchQuery.refetch()
    if (showsHit) void unfilteredQuery.refetch()
  }

  return (
    <Stack gap="md">
      <Group justify="space-between">
        <Title order={2}>{t('vehiclesList.title')}</Title>
        <PrimaryActionButton onClick={() => setCreateOpen(true)}>{t('vehiclesList.newVehicle')}</PrimaryActionButton>
      </Group>

      <ActionBar
        searchValue={query}
        onSearchChange={setQuery}
        selection={{ count: selectedIds.size, onClear: () => setSelectedIds(new Set()) }}
        searchPlaceholder={t('vehiclesList.searchPlaceholder')}
        density={density}
        onDensityChange={setDensity}
        onRefresh={refetchAll}
        refreshing={searchQuery.isRefetching || (showsHit && unfilteredQuery.isRefetching)}
        labels={actionBarLabels}
        filterSlot={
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
        }
        columnsSlot={
          <ColumnConfigPanel
            registry={columnRegistry}
            layout={columnLayout}
            onLayoutChange={gridPrefs.setColumnLayout}
            labels={columnPanelLabels}
          />
        }
      />

      {selectedIds.size > 0 && (
        <SelectionBar
          count={selectedIds.size}
          onClear={() => setSelectedIds(new Set())}
          countLabel={(n) => t('vehiclesList.selection.count', { count: n })}
          clearLabel={t('vehiclesList.selection.clear')}
          actions={[
            {
              label: t('vehiclesList.selection.copyIds'),
              icon: <Copy size={14} />,
              onClick: () => navigator.clipboard.writeText([...selectedIds].join(', ')),
            },
          ]}
        />
      )}

      {result?.resolved && (
        <Alert icon={<Car size={16} />} color="grape" title={t('vehiclesList.resolved.title')}>
          <Group justify="space-between">
            <div>
              <strong>{result.resolved.vehicleNumber}</strong> — <span style={{ fontFamily: 'monospace' }}>{result.resolved.vin}</span>
            </div>
            <Button
              size="xs"
              variant="light"
              leftSection={<ExternalLink size={14} />}
              onClick={() => navigate(`/vehicles/${result.resolved!.id}`)}
            >
              {t('vehiclesList.resolved.open')}
            </Button>
          </Group>
        </Alert>
      )}

      {result && result.pickerCandidates.length > 0 && (
        // ADR-114 (KAN-191 q2, KAN-547): a Wechselschild is legitimate and
        // informational — blue, as in the configurator's picker; only a
        // genuine conflict is a warning.
        <Alert
          icon={isWechselschild(result) ? <Info size={16} /> : <AlertTriangle size={16} />}
          color={isWechselschild(result) ? 'blue' : 'yellow'}
          data-testid={isWechselschild(result) ? 'plate-picker-wechselschild' : 'plate-picker-conflict'}
          title={pickerTitle(t, result)}
        >
          <Picker
            rows={result.pickerCandidates.map((c) => ({
              id: c.id,
              identifier: c.vehicleNumber,
              label: c.vin,
              sublabel: c.plate ?? undefined,
            }))}
            query=""
            onQueryChange={() => {}}
            onSelect={(row) => navigate(`/vehicles/${row.id}`)}
            autoFocus={false}
            emptyLabel={t('vehiclesList.picker.empty')}
          />
        </Alert>
      )}

      <DataGrid<VehicleListItem>
        columns={columns}
        rows={rows}
        getRowId={(row) => row.id}
        sort={sort}
        onSortChange={setSort}
        sortableFields={sortableFields}
        columnLayout={columnLayout}
        onColumnLayoutChange={gridPrefs.setColumnLayout}
        density={density}
        rowHref={(row) => `/vehicles/${row.id}`}
        rowMenuLinkLabels={rowMenuLinkLabels}
        rowActions={(row) => {
          // KAN-503 / ADR-061 — the SAME builder Vehicle 360's header uses,
          // so the list and the detail cannot drift apart (FR-V-16: the
          // actions on a vehicle in the list are the actions on its own
          // screen). The ones that need the detail's own state — the
          // contact picker, the odometer and accessory forms — open the
          // car right there.
          const openAt = (action: VehicleOpenAction) =>
            navigate(`/vehicles/${row.id}`, { state: vehicleOpenState(action) })
          const menu = buildVehicleRowMenu(t, {
            onAllocate: () => openAt('allocate'),
            onRecordOdometer: () => openAt('recordOdometer'),
            onRecordAccessory: () => openAt('recordAccessory'),
            onRecordPlate: () => openAt('recordPlate'),
            onCopyVin: () => void navigator.clipboard.writeText(row.vin),
            onRequestValuation: salesEntitled ? () => navigate(`/valuations/new?vehicle=${row.id}`) : undefined,
            onMerge: canMerge ? () => openAt('merge') : undefined,
          })
          return {
            navigate: [
              {
                label: t('vehiclesList.rowActions.open'),
                icon: <ExternalLink size={16} />,
                onClick: () => navigate(`/vehicles/${row.id}`),
              },
            ],
            ...menu.overflow,
          }
        }}
        selection={{
            selectedIds,
            onSelectionChange: setSelectedIds,
            selectAllLabel: t('common.selectAllLabel'),
            selectRowLabel: (row) => t('common.selectRowLabel', { label: `${row.vehicleNumber} · ${row.vin}` }),
          }}
        loading={!schemaFailed && (gridSchema === undefined || searchQuery.isLoading || (showsHit && unfilteredQuery.isLoading))}
        refetching={gridQuery.isRefetching && !gridQuery.isLoading}
        fetchingNextPage={gridQuery.isFetchingNextPage}
        hasNextPage={Boolean(gridQuery.hasNextPage)}
        onLoadMore={() => gridQuery.fetchNextPage()}
        error={schemaFailed || searchQuery.isError || gridQuery.isError ? t('vehiclesList.loadError') : null}
        onRetry={refetchAll}
        total={gridPage?.filtered.total ?? null}
        totalIsEstimate={gridPage?.filtered.totalIsEstimate ?? false}
        isFiltered={isFiltered}
        labels={dataGridLabels}
        emptyState={{
          icon: <Car size={24} />,
          title: t('vehiclesList.emptyState.title'),
          description: t('vehiclesList.emptyState.description'),
          action: <Button onClick={() => setCreateOpen(true)}>{t('vehiclesList.newVehicle')}</Button>,
        }}
        emptyFilteredState={{
          icon: <Car size={24} />,
          title: t('vehiclesList.emptyFilteredState.title'),
          description: t('vehiclesList.emptyFilteredState.description'),
          action: (
            <Button
              variant="default"
              onClick={() => {
                setQuery('')
                setPredicates([])
                setAppliedViewId(null)
              }}
            >
              {t('vehiclesList.emptyFilteredState.action')}
            </Button>
          ),
        }}
      />

      <VehicleCreateDialog
        opened={createOpen}
        onClose={() => setCreateOpen(false)}
        onCreated={(vehicle) => {
          setCreateOpen(false)
          navigate(`/vehicles/${vehicle.id}`)
        }}
      />
    </Stack>
  )
}

function NotSet() {
  const { t } = useTranslation()
  return <span style={{ fontStyle: 'italic', color: 'var(--mantine-color-gray-5)' }}>{t('common.notSet')}</span>
}

function isWechselschild(result: VehicleSearchResult): boolean {
  return result.pickerCandidates.every((c) => !c.isConflict)
}

function pickerTitle(t: (key: string) => string, result: VehicleSearchResult): string {
  return isWechselschild(result) ? t('vehiclesList.picker.wechselschildTitle') : t('vehiclesList.picker.conflictTitle')
}
