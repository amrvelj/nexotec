import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { Alert, Button, Group, Stack } from '@mantine/core'
import { useDebouncedValue } from '@mantine/hooks'
import { useInfiniteQuery, useQueries, useQuery, useQueryClient } from '@tanstack/react-query'
import { ShieldCheck, Wrench } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import {
  PageTitle,
  Badge,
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
  type SavedView,
  type SortSpec,
  sortSpecFromQueryParam,
  sortSpecToQueryParam,
  toggleColumnVisibility,
  useSetBreadcrumb,
  PrimaryActionButton,
} from '@nexotec/ui-kit'
import { ApiError, api } from '../../../api/client'
import type { GridSchemaRead, ServiceOrderPage, ServiceOrderSummary } from '../../../api/types'
import { useCanWrite } from '../../../auth/useCanWrite'
import { closeOnly } from '../../../shared/closeOnly'
import { useDataGridLabels } from '../../../shared/grid/useDataGridLabels'
import { useGridPreferences } from '../../../shared/grid/useGridPreferences'
import { useRowMenuLinkLabels } from '../../../shared/grid/useRowMenuLinkLabels'
import { useSavedViews } from '../../../shared/grid/useSavedViews'
import { useUiPreferencesContext } from '../../../shared/UiPreferencesContext'
import { useFilterConditionLabels } from '../../../shared/grid/useFilterConditionLabels'
import { useGridToolbarLabels } from '../../../shared/grid/useGridToolbarLabels'
import { useFilterEditorLabels } from '../../../shared/grid/useFilterEditorLabels'
import { useGridFilterPanelLabels, useGridSortedByLabel, useHeadingFilterLabels } from '../../../shared/grid/useGridFilterLabels'
import { toSwissLocale, type SupportedLanguage } from '../../../i18n'
import { defaultVisibilityOf } from '../../../shared/grid/gridDefaults'
import { sortableFieldsOf } from '../../../shared/grid/gridSchema'
import { DOCUMENT_NUMBER_MAX_LENGTH } from '../../../shared/documentNumber'
import { formatCurrencyChf, formatDateOnly } from '../../../shared/format'
import { VIN_LENGTH } from '../../../shared/vin'
import { clockDateTime } from '../phone/workshopTime'
import { CancelServiceOrderDialog } from '../components/CancelServiceOrderDialog'
import { OrderStateBadge } from '../components/OrderStateBadge'
import { WORKSHOP_STATUSES, WorkshopStatusBadge } from '../components/WorkshopStatusBadge'
import { ServiceOrderCreateDialog } from '../components/ServiceOrderCreateDialog'
import { buildServiceOrderRowMenu } from '../components/serviceOrderRowMenu'
import { applyServiceOrderFilters, buildServiceOrderFilterFields, serviceOrderClosingHref, serviceOrderHref } from '../serviceOrderOptions'
import { useContactOrdersFilter } from '../useContactOrdersFilter'
import { useSearchParamsPatch } from '../../../shared/useSearchParamsPatch'
import { parseFiltersParam } from '../../../shared/grid/filtersParam'
import { useOpenOnCreateRequest } from '../../../shared/createRequest'

const GRID_KEY = 'serviceOrders.list'
const DEFAULT_SORT: SortSpec[] = [{ field: 'createdAt', direction: 'desc' }]
/** KAN-1227, KAN-1651: «Fahrzeug · Auftraggeber» starts wide enough for both. An order's car is named by its
 * plate, brand and model («ZH 348 117 · Volkswagen Golf», 28 characters; a VIN is shorter), and the ordering
 * party stands behind it in the smaller type of a second fact: « · Sandra Zimmermann» takes the room of 16. The
 * car keeps its width first (KAN-573), so room for the car alone cut the customer. */
const VEHICLE_AND_PARTY_CHARS = 28 + 16
/** An ordinary location's name («Hauptsitz Zürich»). */
const LOCATION_CHARS = 16
/** A heading's characters: its small capitals, and the room of its sort and filter signs. */
const headingChars = (heading: string) => heading.length + 4
/** KAN-1246, KAN-1651: a column holding one badge starts wide enough for its heading and for the longest text
 * the badge can carry, in the UI language. A badge never wraps, so a column sized by its shorter heading
 * («Kontrolle») cut «Kontrolle nicht bestanden» to «Kontrolle nicht b». `fitChars` counts in the cell's type
 * (14 px), the badge's is 11 px; its pill (padding, border and dot) takes the room of four characters. */
const badgeColumnChars = (heading: string, ...badges: string[]) =>
  Math.max(headingChars(heading), ...badges.map((text) => Math.ceil((text.length * 11) / 14) + 4))

// KAN-812: the chips whose facts this slice has built so far; the server works each out.
// KAN-866: «Ohne Berater» is the module's unassigned queue (D-A-35) — open orders nobody is responsible for.
// KAN-1248: the five chips of the slice page's section 4 in its order — arriving today, pick-up today,
// in the workshop (the car is in the house), waiting for answer, ready for billing — then «Ohne Berater».
const CHIPS = ['arriving_today', 'pick_up_today', 'in_workshop', 'waiting_for_answer', 'ready_for_billing', 'unassigned'] as const
type Chip = (typeof CHIPS)[number]
const isChip = (value: string | null | undefined): value is Chip => (CHIPS as readonly string[]).includes(value ?? '')
// KAN-1207 (UIR-04; ADR-377 (1)): «Alle» and the chips are the toolbar's tabs, one at a time, as today.
const VIEWS = ['all', ...CHIPS] as const
type ViewId = (typeof VIEWS)[number]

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
 * KAN-1668: a contact's number opens it narrowed to that contact's orders (`useContactOrdersFilter`).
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
  const narrowing = useContactOrdersFilter(searchParams, updateUrl)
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
  const chip = isChip(chipParam) ? chipParam : null
  const view: ViewId = chip ?? 'all'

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

  // KAN-1651: what the list is read for (the number, the car with its customer, the workshop status) is always
  // drawn whole. The other default columns are automatic (`auto`, ADR-377 (6)): they join in their order while they
  // fit, and leave from the right when the window is too narrow; the user's own on/off in «Ansicht» lies on top.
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
        meta: { secondary: (row) => row.contact.label, fitChars: VEHICLE_AND_PARTY_CHARS },
      },
      // KAN-942: the car is named by its plate; its VIN beside it, one click away.
      {
        id: 'vehicleVin',
        header: t('serviceOrders.columns.vehicleVin'),
        cell: ({ row }) => row.original.vehicleVin ?? '',
        meta: { mono: true, fitChars: VIN_LENGTH },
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
        meta: { auto: 1, width: 300 },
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
        // KAN-813, criterion 5: read from the server's projection, worked out, never set. None for a
        // cancelled order whose car never came (KAN-950).
        id: 'workshopStatus',
        header: t('serviceOrders.columns.workshopStatus'),
        cell: ({ row }) =>
          row.original.workshopStatus ? <WorkshopStatusBadge status={row.original.workshopStatus} /> : null,
        meta: {
          fitChars: badgeColumnChars(
            t('serviceOrders.columns.workshopStatus'),
            ...WORKSHOP_STATUSES.map((status) => t(`serviceOrder.workshopStatus.${status}`)),
          ),
        },
      },
      {
        // KAN-815, KAN-891 (section 3.9): «Kontrolle nicht bestanden» — a failed check still open, worked out by the server.
        id: 'qualityCheckFailed',
        header: t('serviceOrders.columns.qualityCheckFailed'),
        cell: ({ row }) =>
          row.original.qualityCheckFailed ? <Badge tone="destructive">{t('serviceOrders.qualityCheck.failed')}</Badge> : null,
        meta: {
          auto: 2,
          fitChars: badgeColumnChars(t('serviceOrders.columns.qualityCheckFailed'), t('serviceOrders.qualityCheck.failed')),
        },
      },
      {
        // KAN-862 (ADR-242): «VIN fehlt» — the order names no vehicle record yet; a default column and a filter.
        id: 'vinMissing',
        header: t('serviceOrders.columns.vinMissing'),
        cell: ({ row }) =>
          row.original.vinMissing ? <Badge tone="warning">{t('serviceOrders.vinMissing.badge')}</Badge> : null,
        meta: {
          auto: 3,
          fitChars: badgeColumnChars(t('serviceOrders.columns.vinMissing'), t('serviceOrders.vinMissing.badge')),
        },
      },
      {
        id: 'orderDate',
        header: t('serviceOrders.columns.orderDate'),
        cell: ({ row }) => formatDateOnly(row.original.orderDate, locale),
        meta: { auto: 4, align: 'right', fitChars: headingChars(t('serviceOrders.columns.orderDate')) },
      },
      {
        id: 'locationLabel',
        header: t('serviceOrders.columns.location'),
        cell: ({ row }) => row.original.locationLabel,
        meta: { auto: 5, fitChars: LOCATION_CHARS },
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

  // Default visibility is the registry's (its bundled copy until the served one answers, KAN-946) —
  // a column it does not show by default is one click away.
  const defaultVisible = useMemo(() => defaultVisibilityOf(gridSchema, '/v1/service-orders'), [gridSchema])
  const columnRegistry: ColumnRegistryEntry[] = useMemo(
    () =>
      columns.map((c) => ({
        id: String(c.id),
        label: typeof c.header === 'string' ? c.header : String(c.id),
        defaultVisible: defaultVisible.get(String(c.id)) ?? false,
        locked: c.meta?.locked,
        auto: c.meta?.auto !== undefined,
      })),
    [columns, defaultVisible],
  )
  const columnLayout = useMemo(
    () => gridPrefs.columnLayout ?? defaultColumnLayout(columnRegistry),
    [gridPrefs.columnLayout, columnRegistry],
  )

  const sortParam = sortSpecToQueryParam(sort)
  const { data, fetchNextPage, hasNextPage, isFetchingNextPage, isLoading, isError, error: listError, refetch, isRefetching } = useInfiniteQuery({
    queryKey: ['service-orders', GRID_KEY, debouncedQuery, sortParam, predicates, chip, narrowing.contactId, narrowing.orders],
    queryFn: async ({ pageParam }: { pageParam: string | null }) => {
      const params = new URLSearchParams()
      if (chip) params.set('chip', chip)
      if (narrowing.contactId) params.set('contactId', narrowing.contactId)
      if (narrowing.orders) params.set('contactOrders', narrowing.orders)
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
  const isFiltered = debouncedQuery.length > 0 || predicates.length > 0 || chip !== null || narrowing.chip !== null

  // Each tab's count, a one-row read of its queue alone — never the current search or filters.
  const viewCounts = useQueries({
    queries: VIEWS.map((v) => ({
      queryKey: ['service-orders', 'view-count', v],
      queryFn: () => api.get<ServiceOrderPage>(`/service-orders?${new URLSearchParams(v === 'all' ? { limit: '1' } : { chip: v, limit: '1' })}`),
      // A role without workshop orders reads a 403 here too; the page says so once, above.
      enabled: gridSchema !== undefined,
    })),
    // Only the counts reach the page: a write marking every answer stale (KAN-993) re-renders
    // nothing, so a column toggle stays one grid commit (KAN-1158).
    combine: (results) => results.map((result) => (result.data ? { total: result.data.total, totalIsEstimate: result.data.totalIsEstimate } : null)),
  })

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
    (!appliedView.snapshot.scope || isChip(appliedView.snapshot.scope)) &&
    offeredPredicates(appliedView.snapshot.filters ?? [], filterFields).length === (appliedView.snapshot.filters ?? []).length
      ? appliedView.id
      : null
  const toolbarViews: GridToolbarView[] = [
    ...VIEWS.map((v, i) => ({
      id: v,
      label: t(`serviceOrders.views.${v}`),
      count: viewCounts[i]?.total ?? null,
      countIsEstimate: viewCounts[i]?.totalIsEstimate ?? false,
    })),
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
      activeViewId={appliedViewId ? ownViewId : view}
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
      search={{ value: query, onChange: setQuery, placeholder: t('serviceOrders.searchPlaceholder') }}
      filter={{
        count: predicates.length + (narrowing.chip ? 1 : 0),
        chips: [
          ...(narrowing.chip ? [narrowing.chip] : []),
          ...gridFilterChips(predicates, filterFields, conditionLabels, (fieldId) => setFieldFilter(fieldId, null)),
        ],
        onClearAll: () => {
          narrowing.clear()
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
      onRefresh={() => void refetch()}
      refreshing={isRefetching}
      labels={toolbarLabels}
    />
  )

  const newOrderButton = canWrite ? (
    <PrimaryActionButton onClick={() => setCreateOpen(true)}>{t('serviceOrders.newOrder')}</PrimaryActionButton>
  ) : undefined

  // KAN-1238: a role without workshop orders is told so in one sentence, with no retry. The menu and
  // `RequireModuleRead` follow the session's `readableModules` (KAN-872), so this answers the API's 403
  // when the right was closed after the session was read.
  const forbidden = [schemaError, listError].some((error) => error instanceof ApiError && error.status === 403)
  if (forbidden) {
    return (
      <Stack gap="md">
        <PageTitle>{t('serviceOrders.title')}</PageTitle>
        <Alert color="yellow" icon={<ShieldCheck size={16} />} title={t('serviceOrders.forbidden')} data-testid="service-orders-forbidden" />
      </Stack>
    )
  }

  return (
    <Stack gap="md">
      <Group justify="space-between">
        <PageTitle>{t('serviceOrders.title')}</PageTitle>
        {newOrderButton}
      </Group>

      <DataGrid<ServiceOrderSummary>
        columns={columns}
        rows={rows}
        getRowId={(row) => row.id}
        sort={sort}
        onSortChange={setSort}
        sortableFields={sortableFields}
        density={density}
        toolbar={toolbar}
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
        headingFilters={{
          columnIds: new Set(filterFields.map((f) => f.id)),
          filteredIds: new Set(predicates.map((p) => p.fieldId)),
          renderEditor: (columnId, onClose) => renderEditor(columnId, { onClose }),
          labels: headingFilterLabels,
        }}
        labels={{ ...dataGridLabels, sortedBy }}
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
                setAppliedViewId(null)
                updateUrl({ chip: null })
                narrowing.clear()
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
            onHistory: () => navigate(`${serviceOrderHref(row.id)}?tab=history`),
            onClosing: () => navigate(serviceOrderClosingHref(row.id)),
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
        onClose={() => setCancelOf(closeOnly(cancelOf))}
        onCancelled={() => {
          setCancelOf(closeOnly(cancelOf))
          void queryClient.invalidateQueries({ queryKey: ['service-orders'] })
        }}
        onReload={() => void refetch()}
      />
    </Stack>
  )
}
