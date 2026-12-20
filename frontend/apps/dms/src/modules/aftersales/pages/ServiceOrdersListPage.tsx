import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { Alert, Button, Group, Stack, Title } from '@mantine/core'
import { useDebouncedValue } from '@mantine/hooks'
import { useInfiniteQuery, useQuery, useQueryClient } from '@tanstack/react-query'
import { ShieldCheck, Wrench } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import {
  ActionBar,
  Badge,
  ColumnConfigPanel,
  type ColumnRegistryEntry,
  DataGrid,
  defaultColumnLayout,
  type FilterPredicate,
  type GridColumnDef,
  offeredPredicates,
  OverviewShellRegion,
  type SavedView,
  type SortSpec,
  sortSpecFromQueryParam,
  sortSpecToQueryParam,
  useSetBreadcrumb,
  ViewsAndFilters,
  PrimaryActionButton,
} from '@nexotec/ui-kit'
import { ApiError, api } from '../../../api/client'
import type { GridSchemaRead, ServiceOrderPage, ServiceOrderSummary } from '../../../api/types'
import { useCanWrite } from '../../../auth/useCanWrite'
import { useActionBarLabels } from '../../../hooks/useActionBarLabels'
import { useColumnPanelLabels } from '../../../hooks/useColumnPanelLabels'
import { useDataGridLabels } from '../../../hooks/useDataGridLabels'
import { useGridPreferences } from '../../../hooks/useGridPreferences'
import { useRowMenuLinkLabels } from '../../../hooks/useRowMenuLinkLabels'
import { useSavedViews } from '../../../hooks/useSavedViews'
import { useUiPreferencesContext } from '../../../hooks/UiPreferencesContext'
import { useViewsAndFiltersLabels } from '../../../hooks/useViewsAndFiltersLabels'
import { toSwissLocale, type SupportedLanguage } from '../../../i18n'
import { sortableFieldsOf } from '../../../shared/gridSchema'
import { DOCUMENT_NUMBER_MAX_LENGTH } from '../../../utils/documentNumber'
import { formatCurrencyChf, formatDateOnly } from '../../../utils/format'
import { VIN_LENGTH } from '../../../utils/vin'
import { clockDateTime } from '../phone/workshopTime'
import { CancelServiceOrderDialog } from '../components/CancelServiceOrderDialog'
import { OrderStateBadge } from '../components/OrderStateBadge'
import { WorkshopStatusBadge } from '../components/WorkshopStatusBadge'
import { ServiceOrderCreateDialog } from '../components/ServiceOrderCreateDialog'
import { buildServiceOrderRowMenu } from '../components/serviceOrderRowMenu'
import { applyServiceOrderFilters, buildServiceOrderFilterFields, serviceOrderHref } from '../serviceOrderOptions'
import { useSearchParamsPatch } from '../../../shared/useSearchParamsPatch'
import { parseFiltersParam } from '../../../shared/filtersParam'
import { useOpenOnCreateRequest } from '../../../shared/createRequest'

const GRID_KEY = 'serviceOrders.list'
const DEFAULT_SORT: SortSpec[] = [{ field: 'createdAt', direction: 'desc' }]
/** KAN-1227: «Fahrzeug · Auftraggeber» starts wide enough for a VIN, the separator and a name of about
 * ten characters («Laura Muster»). */
const VEHICLE_AND_PARTY_CHARS = VIN_LENGTH + 13
/** KAN-1246: a column holding one badge starts wide enough for the badge's text in the UI language,
 * plus its pill (padding and border, about two characters). A badge never wraps, so a column sized by
 * its shorter heading («Kontrolle») cut «Kontrolle nicht bestanden» to «Kontrolle nicht b». The badge
 * font (11 px) is smaller than the cell font `fitChars` counts in, so this leaves room to spare. */
const badgeChars = (text: string) => text.length + 2


// KAN-812: the chips whose facts this slice has built so far; the server works each out.
// KAN-866: «Ohne Berater» is the module's unassigned queue (D-A-35) — open orders nobody is responsible for.
// KAN-1248: the five chips of the slice page's section 4 in its order — arriving today, pick-up today,
// in the workshop (the car is in the house), waiting for answer, ready for billing — then «Ohne Berater».
const CHIPS = ['arriving_today', 'pick_up_today', 'in_workshop', 'waiting_for_answer', 'ready_for_billing', 'unassigned'] as const
type Chip = (typeof CHIPS)[number]

/**
 * D1 — the workshop orders (KAN-810 criterion 6). Server-side search and
 * cursor paging over `GET /v1/service-orders`; one filter, the order's state
 * (Anto, 2026-11-26: the chips of the slice page come each with the ticket
 * that builds its fact — KAN-812 brings «Heute erwartet» and «Abholung heute»,
 * sent as `chip`, in the URL). Search, filter and sort
 * live in the URL (ADR-056). KAN-848: the list is on the list-query layer
 * (ADR-179) — every column sorts server-side, the sortable headers and the
 * default visibility are the served schema's (`…/service-orders/grid-schema`),
 * a column's id is its schema field. KAN-858: the filter fields are the
 * served schema's too (`filterFieldsFromGridSchema`), each sent as
 * `filter=field:op[:value]`; every fact of the order is a column (ADR-060).
 */
export function ServiceOrdersListPage() {
  const { t, i18n } = useTranslation()
  const locale = toSwissLocale(i18n.language as SupportedLanguage)
  useSetBreadcrumb([t('shell.nav.orders')])
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const canWrite = useCanWrite('service_orders')
  const dataGridLabels = useDataGridLabels()
  const rowMenuLinkLabels = useRowMenuLinkLabels()
  const columnPanelLabels = useColumnPanelLabels()
  const viewsAndFiltersLabels = useViewsAndFiltersLabels()
  const actionBarLabels = useActionBarLabels()
  const { density, setDensity } = useUiPreferencesContext()
  const gridPrefs = useGridPreferences(GRID_KEY, { sort: DEFAULT_SORT })
  const savedViews = useSavedViews(GRID_KEY)
  // KAN-1107: every URL write patches the params; several in one handler compose.
  const [searchParams, updateUrl] = useSearchParamsPatch()
  const [createOpen, setCreateOpen] = useState(false)
  // KAN-1259: «+ Neu» › «Werkstattauftrag» opens this list's own create dialog.
  const openCreate = useCallback(() => setCreateOpen(true), [])
  useOpenOnCreateRequest(openCreate, canWrite)
  const [cancelOf, setCancelOf] = useState<ServiceOrderSummary | null>(null)
  const [appliedViewId, setAppliedViewId] = useState<string | null>(null)

  // The served registry: which headers sort, which columns show by default. Fetched once; the
  // list waits for it, so a link's sort is neither dropped nor sent unchecked meanwhile.
  const { data: gridSchema, isError: schemaFailed, error: schemaError, refetch: refetchSchema } = useQuery({
    queryKey: ['grid-schema', 'service-orders'],
    queryFn: () => api.get<GridSchemaRead>('/service-orders/grid-schema'),
    staleTime: Infinity,
  })
  const sortableFields = useMemo(() => sortableFieldsOf(gridSchema), [gridSchema])
  // A sort from the URL (hand-edited, or a stale link) keeps only the fields the API sorts by.
  const sort = (searchParams.get('sort') ? sortSpecFromQueryParam(searchParams.get('sort')) : gridPrefs.sort).filter((s) =>
    sortableFields.has(s.field),
  )
  const urlPredicates = parseFiltersParam(searchParams.get('filters'))
  // KAN-812: D1's chips «Heute erwartet» and «Abholung heute» ask the appointment (decision 323).
  const chipParam = searchParams.get('chip')
  const chip = chipParam && (CHIPS as readonly string[]).includes(chipParam) ? (chipParam as Chip) : null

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

  const columns: GridColumnDef<ServiceOrderSummary>[] = useMemo(
    () => [
      {
        id: 'orderNumber',
        header: t('serviceOrders.columns.orderNumber'),
        cell: ({ row }) => row.original.orderNumber,
        // KAN-1227: sized for the order number, not its heading: the longest number a number range
        // can issue is whole («SA-2026-00001» took the 120 px floor and read «SA-2026-0…»).
        meta: { pinned: 'left', mono: true, locked: true, fitChars: DOCUMENT_NUMBER_MAX_LENGTH },
      },
      {
        id: 'vehicleLabel',
        header: t('serviceOrders.columns.vehicleAndContact'),
        // § Composite cells: the vehicle, then the ordering party as the secondary fact. It sorts by
        // the vehicle; the ordering party sorts in its own column.
        cell: ({ row }) => row.original.vehicleLabel,
        // KAN-1227: starts wide enough for a VIN (an order's car before its catalogue match is named by
        // it) and a short name beside it; before, the column took its heading's width and the
        // ordering party read «Lau…».
        meta: { secondary: (row) => row.contact.label, fitChars: VEHICLE_AND_PARTY_CHARS },
      },
      {
        id: 'contactLabel',
        header: t('serviceOrders.columns.contact'),
        cell: ({ row }) => row.original.contact.label,
      },
      {
        id: 'state',
        header: t('serviceOrders.columns.state'),
        // KAN-817 (check 41): a cancelled order whose car is still here stays on the list, marked
        // «Storniert» · «Fahrzeug steht noch bei uns» — wide enough for both badges.
        meta: { width: 300 },
        cell: ({ row }) => (
          <Group gap={4} wrap="nowrap">
            <OrderStateBadge state={row.original.state} />
            {row.original.carStillHere && (
              <Badge tone="warning">
                {t('serviceOrders.carStillHere')}
              </Badge>
            )}
          </Group>
        ),
      },
      {
        // KAN-813, criterion 5: read from the server's projection, worked out, never set.
        id: 'workshopStatus',
        header: t('serviceOrders.columns.workshopStatus'),
        cell: ({ row }) => <WorkshopStatusBadge status={row.original.workshopStatus ?? 'planned'} />,
      },
      {
        // KAN-815, KAN-891 (section 3.9): «Kontrolle nicht bestanden» — a failed check still open, worked out by the server.
        id: 'qualityCheckFailed',
        header: t('serviceOrders.columns.qualityCheckFailed'),
        cell: ({ row }) =>
          row.original.qualityCheckFailed ? <Badge tone="destructive">{t('serviceOrders.qualityCheck.failed')}</Badge> : null,
        meta: { fitChars: badgeChars(t('serviceOrders.qualityCheck.failed')) },
      },
      {
        // KAN-862 (ADR-242): «VIN fehlt» — the order names no vehicle record yet; a default column and a filter.
        id: 'vinMissing',
        header: t('serviceOrders.columns.vinMissing'),
        cell: ({ row }) =>
          row.original.vinMissing ? <Badge tone="warning">{t('serviceOrders.vinMissing.badge')}</Badge> : null,
        meta: { fitChars: badgeChars(t('serviceOrders.vinMissing.badge')) },
      },
      {
        id: 'orderDate',
        header: t('serviceOrders.columns.orderDate'),
        cell: ({ row }) => formatDateOnly(row.original.orderDate, locale),
        meta: { align: 'right' },
      },
      {
        id: 'locationLabel',
        header: t('serviceOrders.columns.location'),
        cell: ({ row }) => row.original.locationLabel,
      },
      {
        // KAN-866: the responsible advisor, an optional column (the served schema hides it by default).
        id: 'advisorLabel',
        header: t('serviceOrders.columns.advisor'),
        cell: ({ row }) => row.original.advisorLabel ?? t('serviceOrder.advisor.unassigned'),
      },
      {
        id: 'createdAt',
        header: t('serviceOrders.columns.createdAt'),
        cell: ({ row }) => clockDateTime(row.original.createdAt, locale),
        meta: { align: 'right' },
      },
      // KAN-858 (ADR-060): the order's other facts — the served schema hides them by default.
      {
        id: 'invoiceRecipientLabel',
        header: t('serviceOrders.columns.invoiceRecipient'),
        cell: ({ row }) => row.original.invoiceRecipient.label,
      },
      {
        id: 'driverLabel',
        header: t('serviceOrders.columns.driver'),
        cell: ({ row }) => row.original.driver?.label ?? '',
      },
      {
        id: 'dropOffAt',
        header: t('serviceOrders.columns.dropOffAt'),
        cell: ({ row }) => (row.original.dropOffAt ? clockDateTime(row.original.dropOffAt, locale) : ''),
        meta: { align: 'right' },
      },
      {
        id: 'pickUpAt',
        header: t('serviceOrders.columns.pickUpAt'),
        cell: ({ row }) => (row.original.pickUpAt ? clockDateTime(row.original.pickUpAt, locale) : ''),
        meta: { align: 'right' },
      },
      {
        id: 'costCeiling',
        header: t('serviceOrders.columns.costCeiling'),
        cell: ({ row }) => (row.original.costCeiling ? formatCurrencyChf(Number(row.original.costCeiling)) : ''),
        meta: { align: 'right' },
      },
      {
        id: 'readyForBillingAt',
        header: t('serviceOrders.columns.readyForBillingAt'),
        cell: ({ row }) => (row.original.readyForBillingAt ? clockDateTime(row.original.readyForBillingAt, locale) : ''),
        meta: { align: 'right' },
      },
      {
        id: 'cancelledAt',
        header: t('serviceOrders.columns.cancelledAt'),
        cell: ({ row }) => (row.original.cancelledAt ? clockDateTime(row.original.cancelledAt, locale) : ''),
        meta: { align: 'right' },
      },
      {
        id: 'cancelReason',
        header: t('serviceOrders.columns.cancelReason'),
        cell: ({ row }) => row.original.cancelReason ?? '',
      },
      {
        id: 'updatedAt',
        header: t('serviceOrders.columns.updatedAt'),
        cell: ({ row }) => clockDateTime(row.original.updatedAt, locale),
        meta: { align: 'right' },
      },
    ],
    [t, locale],
  )

  // KAN-858: the filter fields are the served schema's; empty until it has arrived (the list waits for it).
  const filterFields = useMemo(() => buildServiceOrderFilterFields(t, gridSchema), [t, gridSchema])
  // KAN-458: a predicate from the URL or a saved view this grid does not offer is neither sent nor shown.
  const predicates = offeredPredicates(urlPredicates, filterFields)

  // Default visibility is the served registry's — a column it does not show by default is one click away.
  const defaultVisible = useMemo(() => new Map((gridSchema?.fields ?? []).map((f) => [f.field, f.defaultVisible])), [gridSchema])
  const columnRegistry: ColumnRegistryEntry[] = useMemo(
    () =>
      columns.map((c) => ({
        id: String(c.id),
        label: typeof c.header === 'string' ? c.header : String(c.id),
        defaultVisible: defaultVisible.get(String(c.id)) ?? false,
        locked: c.meta?.locked,
      })),
    [columns, defaultVisible],
  )
  const columnLayout = useMemo(
    () => gridPrefs.columnLayout ?? defaultColumnLayout(columnRegistry),
    [gridPrefs.columnLayout, columnRegistry],
  )

  const sortParam = sortSpecToQueryParam(sort)
  const { data, fetchNextPage, hasNextPage, isFetchingNextPage, isLoading, isError, error: listError, refetch, isRefetching } = useInfiniteQuery({
    queryKey: ['service-orders', GRID_KEY, debouncedQuery, sortParam, predicates, chip],
    queryFn: async ({ pageParam }: { pageParam: string | null }) => {
      const params = new URLSearchParams()
      if (chip) params.set('chip', chip)
      if (debouncedQuery) params.set('q', debouncedQuery)
      if (sortParam) params.set('sort', sortParam)
      applyServiceOrderFilters(params, predicates, filterFields)
      params.set('limit', '50')
      if (pageParam) params.set('cursor', pageParam)
      return api.get<ServiceOrderPage>(`/service-orders?${params.toString()}`)
    },
    initialPageParam: null as string | null,
    getNextPageParam: (lastPage) => lastPage.nextCursor,
    enabled: gridSchema !== undefined,
  })

  const rows = useMemo(() => data?.pages.flatMap((page) => page.items) ?? [], [data])
  const total = data?.pages[0]?.total ?? null
  const totalIsEstimate = data?.pages[0]?.totalIsEstimate ?? false
  const isFiltered = debouncedQuery.length > 0 || predicates.length > 0 || chip !== null
  const currentViewName = (appliedViewId && savedViews.views.find((v) => v.id === appliedViewId)?.name) || t('serviceOrders.allView')

  const applyView = (view: SavedView) => {
    setAppliedViewId(view.id)
    if (view.snapshot.sort) setSort(view.snapshot.sort)
    if (view.snapshot.columnLayout) gridPrefs.setColumnLayout(view.snapshot.columnLayout)
    if (view.snapshot.filters) setPredicates(view.snapshot.filters)
  }

  const newOrderButton = canWrite ? (
    <PrimaryActionButton onClick={() => setCreateOpen(true)}>{t('serviceOrders.newOrder')}</PrimaryActionButton>
  ) : undefined

  // KAN-1238: a role without workshop orders is told so in one sentence, with no retry — the
  // entry shows by the Betrieb's modules, never by role (`navEntitlements.ts`); the API's 403 decides.
  const forbidden = [schemaError, listError].some((error) => error instanceof ApiError && error.status === 403)
  if (forbidden) {
    return (
      <Stack gap="md">
        <Title order={2}>{t('serviceOrders.title')}</Title>
        <Alert color="yellow" icon={<ShieldCheck size={16} />} title={t('serviceOrders.forbidden')} data-testid="service-orders-forbidden" />
      </Stack>
    )
  }

  return (
    <Stack gap="md">
      <Group justify="space-between">
        <Title order={2}>{t('serviceOrders.title')}</Title>
        {newOrderButton}
      </Group>

      <Group gap="xs" data-testid="order-chips">
        <Button variant={chip === null ? 'filled' : 'default'} size="xs" onClick={() => updateUrl({ chip: null })}>
          {t('serviceOrders.chips.all')}
        </Button>
        {CHIPS.map((name) => (
          <Button
            key={name}
            variant={chip === name ? 'filled' : 'default'}
            size="xs"
            onClick={() => updateUrl({ chip: chip === name ? null : name })}
          >
            {t(`serviceOrders.chips.${name}`)}
          </Button>
        ))}
      </Group>

      <OverviewShellRegion
        header={<div />}
        actionBar={
          <ActionBar
            labels={actionBarLabels}
            searchValue={query}
            onSearchChange={setQuery}
            searchPlaceholder={t('serviceOrders.searchPlaceholder')}
            density={density}
            onDensityChange={setDensity}
            onRefresh={() => refetch()}
            refreshing={isRefetching}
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
              <ColumnConfigPanel registry={columnRegistry} layout={columnLayout} onLayoutChange={gridPrefs.setColumnLayout} labels={columnPanelLabels} />
            }
          />
        }
      >
        <DataGrid<ServiceOrderSummary>
          columns={columns}
          rows={rows}
          getRowId={(row) => row.id}
          sort={sort}
          onSortChange={setSort}
          sortableFields={sortableFields}
          density={density}
          rowHref={(row) => serviceOrderHref(row.id)}
          linkComponent={Link}
          // A failed schema read is said, never an endless skeleton (KAN-848 review).
          loading={!schemaFailed && (isLoading || gridSchema === undefined)}
          refetching={isRefetching && !isLoading}
          fetchingNextPage={isFetchingNextPage}
          hasNextPage={Boolean(hasNextPage)}
          onLoadMore={() => fetchNextPage()}
          error={isError || schemaFailed ? t('serviceOrders.loadError') : null}
          onRetry={() => (schemaFailed ? void refetchSchema() : void refetch())}
          total={total}
          totalIsEstimate={totalIsEstimate}
          isFiltered={isFiltered}
          columnLayout={columnLayout}
          onColumnLayoutChange={gridPrefs.setColumnLayout}
          labels={dataGridLabels}
          emptyState={{
            icon: <Wrench size={24} />,
            title: t('serviceOrders.emptyState.title'),
            description: t('serviceOrders.emptyState.description'),
            action: newOrderButton,
          }}
          emptyFilteredState={{
            icon: <Wrench size={24} />,
            title: t('serviceOrders.emptyFilteredState.title'),
            description: t('serviceOrders.emptyFilteredState.description'),
            action: (
              <Button
                variant="default"
                onClick={() => {
                  setQuery('')
                  setPredicates([])
                  updateUrl({ chip: null })
                }}
              >
                {t('serviceOrders.emptyFilteredState.action')}
              </Button>
            ),
          }}
          rowMenuLinkLabels={rowMenuLinkLabels}
          rowActions={(row) =>
            buildServiceOrderRowMenu(t, row, {
              onOpen: () => navigate(serviceOrderHref(row.id)),
              // D8 opens on the order page, which holds the jobs it asks about (KAN-811).
              onRecordAnswer: canWrite ? () => navigate(`${serviceOrderHref(row.id)}?dialog=answer`) : undefined,
              onArrive: canWrite ? () => navigate(`${serviceOrderHref(row.id)}?dialog=arrival`) : undefined,
              // KAN-812: PL3 and D16 open on the order page, which holds the order's planning.
              onPlan: canWrite ? () => navigate(`${serviceOrderHref(row.id)}?tab=planning`) : undefined,
              onNoShow: canWrite ? () => navigate(`${serviceOrderHref(row.id)}?dialog=no-show`) : undefined,
              // KAN-817: D12 and «Fahrzeug geht: festhalten» open on the order page, which holds the stay.
              onHandOver: canWrite ? () => navigate(`${serviceOrderHref(row.id)}?dialog=handover`) : undefined,
              onCarLeaves: canWrite ? () => navigate(`${serviceOrderHref(row.id)}?dialog=car-leaves`) : undefined,
              onCancel: canWrite ? () => setCancelOf(row) : undefined,
            })
          }
        />
      </OverviewShellRegion>

      <ServiceOrderCreateDialog
        opened={createOpen}
        onClose={() => setCreateOpen(false)}
        onCreated={(order) => {
          setCreateOpen(false)
          void queryClient.invalidateQueries({ queryKey: ['service-orders'] })
          navigate(serviceOrderHref(order.id))
        }}
      />
      <CancelServiceOrderDialog
        opened={cancelOf !== null}
        order={cancelOf}
        onClose={() => setCancelOf(null)}
        onCancelled={() => {
          setCancelOf(null)
          void queryClient.invalidateQueries({ queryKey: ['service-orders'] })
        }}
        onReload={() => void refetch()}
      />
    </Stack>
  )
}
