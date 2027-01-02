import { useEffect, useMemo, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { Alert, Anchor, Button, Group, Stack } from '@mantine/core'
import { useDebouncedValue } from '@mantine/hooks'
import { useInfiniteQuery, useQueries, useQuery } from '@tanstack/react-query'
import { ExternalLink, Presentation, Warehouse } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import {
  PageTitle,
  type ColumnRegistryEntry,
  columnWidthForChars,
  DataGrid,
  defaultColumnLayout,
  FilterEditor,
  type FilterPredicate,
  type GridColumnDef,
  GridFilterPanel,
  gridFilterChips,
  GridToolbar,
  type GridToolbarView,
  KeyFigureLine,
  offeredPredicates,
  registryFromColumns,
  type SavedView,
  type SortSpec,
  sortSpecFromQueryParam,
  sortSpecToQueryParam,
  StockConditionBadge,
  StockLifecycleBadge,
  StockReservationBadge,
  toggleColumnVisibility,
  useSetBreadcrumb,
} from '@nexotec/ui-kit'
import { useUiPreferencesContext } from '../../../shared/UiPreferencesContext'
import { AgeingDot } from '../components/AgeingDot'
import { useGridPreferences } from '../../../shared/grid/useGridPreferences'
import { useFilterConditionLabels } from '../../../shared/grid/useFilterConditionLabels'
import { useSavedViews } from '../../../shared/grid/useSavedViews'
import { useGridToolbarLabels } from '../../../shared/grid/useGridToolbarLabels'
import { useFilterEditorLabels } from '../../../shared/grid/useFilterEditorLabels'
import { useGridFilterPanelLabels, useGridSortedByLabel, useHeadingFilterLabels } from '../../../shared/grid/useGridFilterLabels'
import { api } from '../../../api/client'
import { toSwissLocale, type SupportedLanguage } from '../../../i18n'
import {
  applyStockFilters,
  buildStockFilterFields,
  translatedStockConditionLabel,
  translatedStockLifecycleLabel,
  translatedStockReservationLabel,
} from '../stockOptions'
import { stockViewOf, stockViews, type StockViewId } from '../stockViews'
import { calendarWeek, DATE_LENGTH, formatCurrencyChf, formatDate, formatDateOnly, formatNumber, formatKilometres, KILOMETRES_LENGTH } from '../../../shared/format'
import { VIN_LENGTH } from '../../../shared/vin'
import { GroupStockGrid } from '../components/GroupStockGrid'
import { buildStockGroupColumns } from '../columns/stockGroupColumns'
import { stockBadgeWidths } from '../columns/stockBadgeWidths'
import { STOCK_LIST_VEHICLE_COLUMN_WIDTH } from '../columns/stockVehicleColumn'
import { buildStockRowMenu, stockOpenState, type StockOpenAction } from '../components/stockRowMenu'
import { AddToPipelineButton } from '../components/AddToPipelineButton'
import { useStockKeyFiguresFold } from '../components/useStockKeyFiguresFold'
import { useCustomerView } from '../components/useCustomerView'
import { isCarFactField, useCarFactValues } from '../columns/useCarFactValues'
import { carFactColumns } from '../columns/carFactColumns'
import { formatMarginPercent } from '../components/stock-detail/carMargin'
import { useCanWrite } from '../../../auth/useCanWrite'
import { MARGIN_FIGURE_MODULES, useReadsWithPrices } from '../../../auth/useReadsWithPrices'
import { ScopeSwitchMenu, type StockScope } from '../components/ScopeSwitchMenu'
import type { GridSchemaRead, StockFiguresRead, StockItemPage, StockItemRead } from '../../../api/types'
import { defaultVisibilityOf } from '../../../shared/grid/gridDefaults'
import { shownColumns, sortableFieldsOf, withheldFieldsOf } from '../../../shared/grid/gridSchema'
import { useDataGridLabels } from '../../../shared/grid/useDataGridLabels'
import { useRowMenuLinkLabels } from '../../../shared/grid/useRowMenuLinkLabels'
import { useSearchParamsPatch } from '../../../shared/useSearchParamsPatch'
import { parseFiltersParam } from '../../../shared/grid/filtersParam'

const GRID_KEY = 'inventory.stock.list'
// KAN-1205: the drawing's «sortiert nach Standtage ▼», the longest on the lot first.
const DEFAULT_SORT: SortSpec[] = [{ field: 'daysInStock', direction: 'desc' }]

/** «Kundenansicht»'s columns (KAN-1205, screen 2 of the ticket, those the list has today): the car
 * and its price, nothing internal — no purchase price, cost, margin, days, seller, remarks, listing
 * state, plate or VIN. Its price column is named for the customer. */
const CUSTOMER_COLUMNS = [
  'stockNumber',
  'vehicleLabel',
  'condition',
  'lifecycleStatus',
  // The drawing's customer status names «Reserviert» (answer 2 «A»: today's two columns).
  'reservationState',
  'firstRegistrationDate',
  'odometerKm',
  'exteriorColour',
  'bodyStyle',
  'locationLabel',
  'effectivePrice',
]
/** «Kundenansicht» lists every car with a sale price, in stock or ordered (KAN-1363; Anto,
 * 24.12.2026, option C, replacing KAN-1205's answer 2 «A»): an ordered car may carry a price and be
 * published online since KAN-1264, so the customer view shows it too. A car without a price — in
 * stock or not — is left out. The server refuses a price at or below zero (`price_not_positive`),
 * so «above zero» is «has a price»; a bound drops a record without a value (ADR-377 (3)). */
const FOR_SALE = 'effectivePrice:greaterThan:0'

export function StockListPage() {
  const { t, i18n } = useTranslation()
  const dataGridLabels = useDataGridLabels()
  const sortedBy = useGridSortedByLabel()
  const rowMenuLinkLabels = useRowMenuLinkLabels()
  const toolbarLabels = useGridToolbarLabels()
  const editorLabels = useFilterEditorLabels()
  const carFacts = useCarFactValues()
  const filterPanelLabels = useGridFilterPanelLabels()
  const headingFilterLabels = useHeadingFilterLabels()
  const conditionLabels = useFilterConditionLabels()
  const locale = toSwissLocale(i18n.language as SupportedLanguage)
  useSetBreadcrumb([t('stockList.title')])
  const navigate = useNavigate()
  const { density, setDensity } = useUiPreferencesContext()
  const gridPrefs = useGridPreferences(GRID_KEY, { sort: DEFAULT_SORT })
  const savedViews = useSavedViews(GRID_KEY)
  const keyFigures = useStockKeyFiguresFold()
  // KAN-1107: every URL write patches the params; several in one handler compose.
  const [searchParams, updateUrl] = useSearchParamsPatch()
  // § ADR-056 — search, filters, sort AND scope live in the URL, so a group-
  // scope list can be bookmarked, shared and reloaded (KAN-152). Own scope
  // is the default and leaves no parameter.
  const scope: StockScope = searchParams.get('scope') === 'group' ? 'group' : 'own'
  // KAN-1205: «Kundenansicht», never on the group's list (answer 5 «A»).
  const [customerViewOn, setCustomerView] = useCustomerView()
  const customerView = customerViewOn && scope === 'own'

  // KAN-461: the endpoint's served column registry — which fields filter,
  // under which conditions, which headers sort, which columns show by
  // default. Fetched once; the list waits for it, so a link's filters are
  // neither dropped nor sent unchecked meanwhile.
  const { data: gridSchema, isError: schemaFailed, refetch: refetchSchema } = useQuery({
    queryKey: ['grid-schema', 'stock-items'],
    queryFn: () => api.get<GridSchemaRead>('/inventory/stock-items/grid-schema'),
    staleTime: Infinity,
  })
  const sortableFields = useMemo(() => sortableFieldsOf(gridSchema), [gridSchema])
  const withheld = useMemo(() => withheldFieldsOf(gridSchema), [gridSchema])
  // Until the schema answers: the figures shown by default that this session is known not to read.
  const marginShown = useReadsWithPrices(...MARGIN_FIGURE_MODULES)
  const stockPricesShown = useReadsWithPrices('stock')

  const storedSort = searchParams.get('sort') ? sortSpecFromQueryParam(searchParams.get('sort')) : gridPrefs.sort
  // KAN-458: a predicate from the URL or a saved view that this grid does
  // not offer is neither sent nor shown as an active filter.
  const filterFields = useMemo(() => buildStockFilterFields(t, gridSchema), [t, gridSchema])
  const storedFilters = useMemo(
    () => parseFiltersParam(searchParams.get('filters')),
    [searchParams]
  )
  const offered = offeredPredicates(storedFilters, filterFields)
  // «Kundenansicht» hides the internal views and filters: it lists every car for sale.
  const predicates = customerView ? [] : offered
  // …and sorts only by what it shows; a stored sort by a figure since withheld (KAN-872) is not sent.
  const sort = storedSort.filter((s) => (customerView ? CUSTOMER_COLUMNS.includes(s.field) : !withheld.has(s.field)))

  const setSort = (next: SortSpec[]) => {
    // «Kundenansicht» sorts in the URL only: the seller's own stored sort is theirs (KAN-1205 review).
    if (!customerView) gridPrefs.setSort(next)
    updateUrl({ sort: sortSpecToQueryParam(next) ?? null })
  }

  const [appliedViewId, setAppliedViewId] = useState<string | null>(null)

  const setScope = (next: StockScope) => {
    // The two grids filter on different fields (the group grid on the
    // Betrieb alone, § ADR-055, KAN-565), so a scope switch drops the
    // filters either way: a shared URL must never claim a filter the grid it
    // opens does not apply (§ ADR-058).
    updateUrl(next === 'group' ? { scope: 'group', filters: null } : { scope: null, filters: null })
    // A saved view is a set of filters (§ ADR-058); with its filters gone,
    // the control must stop naming it.
    setAppliedViewId(null)
  }

  // The group grid sorts on its own short list (the backend's
  // GROUP_STOCK_SORT_FIELDS: no private value orders a sister's rows,
  // ADR-055); its sort lives in the URL alone (its column layout is persisted
  // under its own grid key, GroupStockGrid, KAN-357). A sort it cannot apply —
  // the own grid's price, carried over by a scope switch or a link — is
  // narrowed away, never sent (KAN-461).
  const urlGroupSort = searchParams.get('sort') ? sortSpecFromQueryParam(searchParams.get('sort')) : []
  // The fields the group grid's own headers sort (stockGroupColumns; the
  // backend's list is held to them by test_inventory_group_listing_api.py).
  const groupSortFields = useMemo(
    () => new Set(buildStockGroupColumns(t, locale).flatMap((c) => (c.meta?.sortField ? [c.meta.sortField] : []))),
    [t, locale]
  )
  const offeredGroupSort = urlGroupSort.filter((s) => groupSortFields.has(s.field))
  const groupSort = offeredGroupSort.length > 0 ? offeredGroupSort : [{ field: 'updatedAt', direction: 'desc' } as SortSpec]
  const setGroupSort = (next: SortSpec[]) => {
    updateUrl({ sort: sortSpecToQueryParam(next) ?? null })
  }

  const setPredicates = (next: FilterPredicate[]) => {
    updateUrl({ filters: next.length > 0 ? JSON.stringify(next) : null })
  }
  /** A field's one filter (ADR-102) replaced, or dropped with `null`: the view is now the user's own. */
  const setFieldFilter = (fieldId: string, next: FilterPredicate | null) => {
    setPredicates([...predicates.filter((p) => p.fieldId !== fieldId), ...(next ? [next] : [])])
    setAppliedViewId(null)
  }

  const [query, setQuery] = useState(() => searchParams.get('q') ?? '')
  const [debouncedQuery] = useDebouncedValue(query, 250)
  useEffect(() => {
    updateUrl({ q: debouncedQuery || null })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [debouncedQuery])

  const sortParam = sortSpecToQueryParam(sort)
  const searchIn = customerView ? 'vehicle' : 'all'
  /** The list's search and filters as the endpoint takes them — the list, its figures and its views' counts. */
  const listParams = (extra: FilterPredicate[] | null = predicates) => {
    const params = new URLSearchParams()
    if (debouncedQuery) params.set('q', debouncedQuery)
    if (customerView) {
      params.set('searchIn', 'vehicle')
      params.append('filter', FOR_SALE)
    }
    if (extra) applyStockFilters(params, extra, filterFields)
    return params
  }

  const { data, fetchNextPage, hasNextPage, isFetchingNextPage, isLoading, isError, refetch, isRefetching } =
    useInfiniteQuery({
      queryKey: ['stock-items', GRID_KEY, debouncedQuery, sortParam, predicates, searchIn],
      queryFn: async ({ pageParam }: { pageParam: string | null }) => {
        const params = listParams()
        if (sortParam) params.set('sort', sortParam)
        params.set('limit', '50')
        if (pageParam) params.set('cursor', pageParam)
        return api.get<StockItemPage>(`/inventory/stock-items?${params.toString()}`)
      },
      initialPageParam: null as string | null,
      getNextPageParam: (lastPage) => lastPage.nextCursor,
      enabled: scope === 'own' && gridSchema !== undefined,
    })

  const rows = useMemo(() => data?.pages.flatMap((page) => page.items) ?? [], [data])
  const total = data?.pages[0]?.total ?? null
  const totalIsEstimate = data?.pages[0]?.totalIsEstimate ?? false

  // KAN-1205 (answer 4 «A»): the key figures and the totals row over every car the list holds with
  // its search and filters, from the server — the list loads 50 rows at a time. None in «Kundenansicht».
  const { data: figures } = useQuery({
    queryKey: ['stock-items', 'figures', debouncedQuery, predicates],
    queryFn: () => api.get<StockFiguresRead>(`/inventory/stock-items/figures?${listParams().toString()}`),
    enabled: scope === 'own' && gridSchema !== undefined && !customerView,
  })

  // KAN-1205 (answer 3 «A»): the standard views as tabs, each with its count over the whole stock.
  const views = useMemo(() => stockViews(filterFields), [filterFields])
  const viewCounts = useQueries({
    queries: views.map((view) => ({
      queryKey: ['stock-items', 'view-count', view.id],
      queryFn: () => {
        const params = new URLSearchParams()
        applyStockFilters(params, view.predicates, filterFields)
        params.set('limit', '1')
        return api.get<StockItemPage>(`/inventory/stock-items?${params.toString()}`)
      },
      enabled: scope === 'own' && gridSchema !== undefined && !customerView,
    })),
    // KAN-1567: only the counts reach the page, structurally shared — a write marking every answer
    // stale (KAN-993) re-renders no grid (KAN-1158), as ContactsListPage's counts (KAN-1206).
    combine: (results) => results.map((result) => (result.data ? { total: result.data.total, totalIsEstimate: result.data.totalIsEstimate } : null)),
  })

  // § ADR-060 — every persisted field is a column (KAN-461: the served
  // registry, app/inventory/services/stock_grid.py). Which ones show by
  // default and which sort come from the schema; this page says only how a
  // value is drawn, in the order Anto chose (KAN-1205, 22.12.2026): the car's
  // facts, then availability, then money.
  const columns: GridColumnDef<StockItemRead>[] = useMemo(() => {
    const yesNo = (value: boolean | null | undefined) => (value == null ? '—' : value ? t('common.yes') : t('common.no'))
    const badgeWidths = stockBadgeWidths(t)
    return shownColumns<GridColumnDef<StockItemRead>>([
      {
        id: 'stockNumber',
        header: t('stockList.columns.stockNumber'),
        cell: ({ row }) => row.original.stockNumber,
        meta: { pinned: 'left', mono: true, locked: true, width: 96 },
      },
      {
        id: 'vehicleLabel',
        header: t('stockList.columns.vehicle'),
        cell: ({ row }) => <span style={{ fontWeight: 600 }}>{row.original.vehicleLabel}</span>,
        // KAN-1205 (Anto, 22.12.2026): Lagernr. and Fahrzeug are frozen; the name takes the spare width.
        meta: { locked: true, pinned: 'left', width: STOCK_LIST_VEHICLE_COLUMN_WIDTH, grow: true, secondary: (row) => row.vin },
      },
      {
        id: 'condition',
        header: t('stockList.columns.condition'),
        cell: ({ row }) => (
          <StockConditionBadge condition={row.original.condition} label={translatedStockConditionLabel(t, row.original.condition)} />
        ),
        meta: { width: badgeWidths.condition },
      },
      {
        id: 'firstRegistrationDate',
        // KAN-1205: the drawing's short heading; the column chooser and the filters keep the full name.
        header: t('stockList.columnsShort.firstRegistrationDate'),
        cell: ({ row }) => (row.original.firstRegistrationDate ? formatDateOnly(row.original.firstRegistrationDate, locale) : '—'),
        // KAN-1651: a whole date, by its characters: at 104 px it read «08.09.20…».
        meta: { width: columnWidthForChars(DATE_LENGTH), columnLabel: t('stockList.columns.firstRegistrationDate') },
      },
      {
        id: 'odometerKm',
        header: t('stockList.columnsShort.odometerKm'),
        cell: ({ row }) => (row.original.odometerKm != null ? formatKilometres(row.original.odometerKm) : '—'),
        // KAN-1806: a six-digit mileage in full, by its characters: at 104 px it read «142'300 …».
        meta: { width: columnWidthForChars(KILOMETRES_LENGTH), align: 'right', columnLabel: t('stockList.columns.odometerKm') },
      },
      // KAN-1321 (Anto, 22.12.2026, KAN-1205): Treibstoff, Getriebe and PS after «Kilometerstand».
      ...carFactColumns(t, carFacts),
      // KAN-461: the persisted fields the grid did not offer before.
      {
        id: 'exteriorColour',
        header: t('stockList.columns.exteriorColour'),
        cell: ({ row }) => row.original.exteriorColour ?? '—',
        meta: { width: 156 },
      },
      {
        id: 'lifecycleStatus',
        header: t('stockList.columns.lifecycleStatus'),
        cell: ({ row }) => (
          <StockLifecycleBadge status={row.original.lifecycleStatus} label={translatedStockLifecycleLabel(t, row.original.lifecycleStatus)} />
        ),
        meta: { width: badgeWidths.lifecycleStatus },
      },
      {
        id: 'reservationState',
        header: t('stockList.columns.reservationState'),
        cell: ({ row }) => (
          <StockReservationBadge state={row.original.reservationState} label={translatedStockReservationLabel(t, row.original.reservationState)} />
        ),
        meta: { width: badgeWidths.reservationState },
      },
      // KAN-739: the location's name (rule 2's copy beside locationId).
      {
        id: 'locationLabel',
        header: t('stockList.columns.location'),
        cell: ({ row }) => row.original.locationLabel ?? '—',
        meta: { width: 116 },
      },
      // KAN-926 (PRD-Stock FR-I-14): whole days on the lot, derived on read —
      // to today, or to the day the car left stock; «—» for a pipeline car.
      {
        id: 'daysInStock',
        header: t('stockList.columns.daysInStock'),
        // KAN-1205: with the traffic light on it (the Standtage-Ampel's colour).
        cell: ({ row }) =>
          row.original.daysInStock != null ? (
            <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
              {row.original.ageingBucket && <AgeingDot bucket={row.original.ageingBucket} />}
              {formatNumber(row.original.daysInStock)}
            </span>
          ) : (
            '—'
          ),
        meta: { align: 'right', width: 128 },
      },
      {
        id: 'effectivePrice',
        header: t('stockList.columns.effectivePrice'),
        cell: ({ row }) => (row.original.effectivePrice != null ? formatCurrencyChf(Number(row.original.effectivePrice)) : '—'),
        meta: { width: 144, align: 'right' },
      },
      // KAN-1205 (Anto, 22.12.2026): shown by themselves as the window allows, in this order; the
      // user's own on/off lies on top.
      // KAN-1322: «Marge» first — the server's margin (the read's `margin`, KAN-1327), never worked out
      // here; «—» while it is not known. KAN-872: a withheld figure has no column (`shownColumns`).
      {
        id: 'margin',
        header: t('stockList.columns.margin'),
        cell: ({ row }) => (row.original.margin != null ? formatCurrencyChf(Number(row.original.margin)) : '—'),
        // Wide enough for the totals row's «CHF 22'886.12 · 13.9 %» (the layout lane proves it uncut).
        meta: { auto: 1, width: 192, align: 'right' },
      },
      {
        id: 'bodyStyle',
        header: t('stockList.columns.bodyStyle'),
        cell: ({ row }) => (row.original.bodyStyle ? carFacts.label('bodyStyle', row.original.bodyStyle) : '—'),
        meta: { auto: 2, width: 120 },
      },
      {
        id: 'listPrice',
        header: t('stockList.columns.listPrice'),
        cell: ({ row }) => (row.original.listPrice != null ? formatCurrencyChf(Number(row.original.listPrice)) : '—'),
        meta: { auto: 3, width: 148, align: 'right' },
      },
      {
        id: 'purchaseDate',
        header: t('stockList.columns.purchaseDate'),
        cell: ({ row }) => (row.original.purchaseDate ? formatDateOnly(row.original.purchaseDate, locale) : '—'),
        meta: { auto: 4, width: 140 },
      },
      {
        id: 'purchasePrice',
        header: t('stockList.columns.purchasePrice'),
        cell: ({ row }) => (row.original.purchasePrice != null ? formatCurrencyChf(Number(row.original.purchasePrice)) : '—'),
        meta: { auto: 5, width: 148, align: 'right' },
      },
      // KAN-1129 PR-4b (ADR-361): the car's current Kontrollschild in the group's register, Vehicle's value.
      {
        id: 'plate',
        header: t('stockList.columns.plate'),
        cell: ({ row }) => row.original.plate ?? '—',
        meta: { auto: 6, width: 148, mono: true },
      },
      // Every other column, one click away (ADR-060).
      {
        id: 'updatedAt',
        header: t('stockList.columns.changed'),
        cell: ({ row }) => formatDate(row.original.updatedAt, locale),
        meta: { align: 'right' },
      },
      // ADR-060: every persisted field is a column — VIN hidden by default
      // (already ride-alongs as vehicleLabel's secondary line above).
      {
        id: 'vin',
        header: t('stockList.columns.vin'),
        cell: ({ row }) => row.original.vin ?? '—',
        meta: { mono: true, fitChars: VIN_LENGTH },
      },
      // § ADR-060 — every persisted field is a column; a documented
      // subset (the ones above) is visible by default. These remaining
      // fields round out the registry toward its full target without
      // claiming an exact count.
      {
        id: 'ageingBucket',
        header: t('stockList.columns.ageingBucket'),
        cell: ({ row }) => (row.original.ageingBucket ? <AgeingDot bucket={row.original.ageingBucket} /> : '—'),
      },
      {
        id: 'basePrice',
        header: t('stockList.columns.basePrice'),
        cell: ({ row }) => (row.original.basePrice != null ? formatCurrencyChf(Number(row.original.basePrice)) : '—'),
        meta: { align: 'right' },
      },
      {
        id: 'notionalInputTaxAmount',
        header: t('stockList.columns.notionalInputTaxAmount'),
        cell: ({ row }) => (row.original.notionalInputTaxAmount != null ? formatCurrencyChf(Number(row.original.notionalInputTaxAmount)) : '—'),
        meta: { align: 'right' },
      },
      {
        id: 'isInvoiceable',
        header: t('stockList.columns.isInvoiceable'),
        cell: ({ row }) => yesNo(row.original.isInvoiceable),
      },
      {
        id: 'supplierLabel',
        header: t('stockList.columns.supplierName'),
        // KAN-465: the supplier contact's name, linking to the contact; a booking from before keeps its typed name.
        cell: ({ row }) =>
          row.original.supplierContactId ? (
            <Anchor
              component={Link}
              to={`/contacts/${row.original.supplierContactId}`}
              fz="sm"
              onClick={(event) => event.stopPropagation()}
            >
              {row.original.supplierLabel ?? '—'}
            </Anchor>
          ) : (
            (row.original.supplierLabel ?? '—')
          ),
      },
      {
        id: 'orderDate',
        header: t('stockList.columns.orderDate'),
        cell: ({ row }) => (row.original.orderDate ? formatDateOnly(row.original.orderDate, locale) : '—'),
      },
      {
        id: 'expectedDelivery',
        header: t('stockList.columns.expectedDelivery'),
        // KAN-1265 PR 9a-2 (Anto, 24.12.2026, ruling j): the calendar week, as on the car page; sorted
        // and filtered by the day underneath (the server's).
        cell: ({ row }) =>
          row.original.expectedDelivery
            ? t('stockList.columns.expectedDeliveryWeek', { week: calendarWeek(row.original.expectedDelivery) })
            : '—',
      },
      {
        id: 'pipelineRef',
        header: t('stockList.columns.pipelineRef'),
        cell: ({ row }) => row.original.pipelineRef ?? '—',
        meta: { mono: true },
      },
      // KAN-190 (ADR-060): the configuration's label, rule 2's copy on the item.
      {
        id: 'configurationLabel',
        header: t('stockList.columns.configuration'),
        cell: ({ row }) => row.original.configurationLabel ?? '—',
      },
      {
        id: 'inStockAt',
        header: t('stockList.columns.inStockAt'),
        cell: ({ row }) => (row.original.inStockAt ? formatDate(row.original.inStockAt, locale) : '—'),
        meta: { align: 'right' },
      },
      {
        id: 'tradeInVin',
        header: t('stockList.columns.tradeInVin'),
        cell: ({ row }) => row.original.tradeInVin ?? '—',
        meta: { mono: true, fitChars: VIN_LENGTH },
      },
      {
        id: 'tradeInSignedAt',
        header: t('stockList.columns.tradeInSignedAt'),
        cell: ({ row }) => (row.original.tradeInSignedAt ? formatDate(row.original.tradeInSignedAt, locale) : '—'),
        meta: { align: 'right' },
      },
      {
        id: 'supplierIsVatRegistered',
        header: t('stockList.columns.supplierIsVatRegistered'),
        cell: ({ row }) => yesNo(row.original.supplierIsVatRegistered),
      },
      {
        id: 'purchaseInvoiceRef',
        header: t('stockList.columns.purchaseInvoiceRef'),
        cell: ({ row }) => row.original.purchaseInvoiceRef ?? '—',
        meta: { mono: true },
      },
      {
        id: 'notionalInputTaxApplicable',
        header: t('stockList.columns.notionalInputTaxApplicable'),
        cell: ({ row }) => yesNo(row.original.notionalInputTaxApplicable),
      },
      {
        id: 'notionalInputTaxRate',
        header: t('stockList.columns.notionalInputTaxRate'),
        cell: ({ row }) =>
          row.original.notionalInputTaxRate != null ? `${formatNumber(Number(row.original.notionalInputTaxRate), 2)} %` : '—',
        meta: { align: 'right' },
      },
      {
        id: 'notionalInputTaxOverridden',
        header: t('stockList.columns.notionalInputTaxOverridden'),
        cell: ({ row }) => yesNo(row.original.notionalInputTaxOverridden),
      },
      // KAN-1263's used-car facts, hidden by default (KAN-1205; ADR-060).
      {
        id: 'lastMfkDate',
        header: t('stockList.columns.lastMfkDate'),
        cell: ({ row }) => (row.original.lastMfkDate ? formatDateOnly(row.original.lastMfkDate, locale) : '—'),
      },
      {
        id: 'previousOwnerCount',
        header: t('stockList.columns.previousOwnerCount'),
        cell: ({ row }) => (row.original.previousOwnerCount != null ? formatNumber(row.original.previousOwnerCount) : '—'),
        meta: { align: 'right' },
      },
      {
        id: 'serviceBookComplete',
        header: t('stockList.columns.serviceBookComplete'),
        cell: ({ row }) => yesNo(row.original.serviceBookComplete),
      },
      {
        id: 'internalNote',
        header: t('stockList.columns.internalNote'),
        cell: ({ row }) => row.original.internalNote ?? '—',
      },
      {
        id: 'valuationRefAmount',
        header: t('stockList.columns.valuationRefAmount'),
        cell: ({ row }) => (row.original.valuationRefAmount != null ? formatCurrencyChf(Number(row.original.valuationRefAmount)) : '—'),
        meta: { align: 'right' },
      },
      {
        id: 'valuationRefValuedAt',
        header: t('stockList.columns.valuationRefValuedAt'),
        cell: ({ row }) => (row.original.valuationRefValuedAt ? formatDate(row.original.valuationRefValuedAt, locale) : '—'),
        meta: { align: 'right' },
      },
      {
        id: 'valuationRefSource',
        header: t('stockList.columns.valuationRefSource'),
        cell: ({ row }) => row.original.valuationRefSource ?? '—',
      },
      {
        id: 'createdAt',
        header: t('stockList.columns.createdAt'),
        cell: ({ row }) => formatDate(row.original.createdAt, locale),
        meta: { align: 'right' },
      },
    ], gridSchema, [...(marginShown ? [] : ['margin']), ...(stockPricesShown ? [] : ['purchasePrice'])])
  }, [t, locale, carFacts, gridSchema, marginShown, stockPricesShown])

  // KAN-1205: «Kundenansicht»'s own fixed set, its price named for the customer. Every car it lists
  // has a price (KAN-1363, `FOR_SALE`).
  const customerColumns: GridColumnDef<StockItemRead>[] = useMemo(
    () =>
      CUSTOMER_COLUMNS.flatMap((id): GridColumnDef<StockItemRead>[] => {
        const column = columns.find((c) => c.id === id)
        if (!column) return []
        if (id === 'effectivePrice') {
          return [
            {
              ...column,
              header: t('stockList.customerView.price'),
              // Its heading is longer than the seller's «Effektivpreis».
              meta: { ...column.meta, width: 196 },
              cell: ({ row }) =>
                row.original.effectivePrice != null ? formatCurrencyChf(Number(row.original.effectivePrice)) : '—',
            } as GridColumnDef<StockItemRead>,
          ]
        }
        // The VIN under the car's name goes too.
        if (id === 'vehicleLabel') return [{ ...column, meta: { ...column.meta, secondary: undefined } }]
        return [{ ...column, meta: { ...column.meta, auto: undefined } }]
      }),
    [columns, t]
  )

  // KAN-461: default visibility is the registry's — a column it does not show by
  // default is one click away. The bundled copy says it until the served one answers (KAN-946).
  const defaultVisible = useMemo(
    () => defaultVisibilityOf(gridSchema, '/v1/inventory/stock-items'),
    [gridSchema]
  )

  const columnRegistry: ColumnRegistryEntry[] = useMemo(
    () =>
      // The registry decides (KAN-461); a column it does not know is hidden. A column the list
      // shows by itself as the width allows (`meta.auto`) is shown by default while it fits.
      registryFromColumns(columns).map((entry) => ({ ...entry, defaultVisible: defaultVisible.get(entry.id) ?? false })),
    [columns, defaultVisible]
  )
  // A user with no saved layout sees the documented default subset, the
  // rest one click away (ADR-060): DataGrid without a layout would render
  // every column, defaultVisible ignored (KAN-361). Panel and grid read
  // this one value.
  const columnLayout = useMemo(
    () => gridPrefs.columnLayout ?? defaultColumnLayout(columnRegistry),
    [gridPrefs.columnLayout, columnRegistry]
  )

  const isFiltered = debouncedQuery.length > 0 || predicates.length > 0

  // KAN-430: the intake writes a configuration and a stock item; a role
  // that may write neither is not offered it.
  const canWriteStockItems = useCanWrite('stock_items')
  const canWriteConfigurations = useCanWrite('configurations')
  const canBookPurchase = useCanWrite('stock_acquisition')
  const canChangeCondition = useCanWrite('stock_condition')
  const canCreateContract = useCanWrite('sales_contracts')
  const canCreateOffer = useCanWrite('sales_offers')
  const canCorrectVin = useCanWrite('stock_vin_correction')
  const canAddVehicle = canWriteStockItems && canWriteConfigurations

  const applyView = (view: SavedView) => {
    setAppliedViewId(view.id)
    if (view.snapshot.sort) setSort(view.snapshot.sort)
    if (view.snapshot.columnLayout) gridPrefs.setColumnLayout(view.snapshot.columnLayout)
    setPredicates(view.snapshot.filters ?? [])
  }

  // The tabs (ADR-377 (1)): the standard views, then the user's own (KAN-1284). The current one is
  // the own view applied, else the standard view whose filters these are exactly.
  const standardViewId: StockViewId | null = appliedViewId ? null : stockViewOf(predicates, views)
  // ADR-102: an own view whose filters the grid narrowed is not the one shown — no tab is current.
  const appliedView = savedViews.views.find((v) => v.id === appliedViewId)
  const ownViewId =
    appliedView && offeredPredicates(appliedView.snapshot.filters ?? [], filterFields).length === (appliedView.snapshot.filters ?? []).length
      ? appliedView.id
      : null
  const toolbarViews: GridToolbarView[] = customerView
    ? [{ id: 'all', label: t('stockList.views.all'), count: total, countIsEstimate: totalIsEstimate }]
    : [
        ...views.map((view, i) => {
          const counted = viewCounts[i]
          return {
            id: view.id,
            label: t(`stockList.views.${view.labelKey}`),
            count: counted?.total ?? null,
            countIsEstimate: counted?.totalIsEstimate ?? false,
          }
        }),
        ...savedViews.views.map((view) => ({ id: view.id, label: view.name, own: true, isDefault: view.isDefault })),
      ]
  const selectView = (id: string) => {
    const standard = views.find((view) => view.id === id)
    if (standard) {
      setPredicates(standard.predicates)
      setAppliedViewId(null)
      return
    }
    const own = savedViews.views.find((view) => view.id === id)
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
        // KAN-1321, KAN-1310: these three tick the reference list's values (codes on the wire).
        values={isCarFactField(fieldId) ? carFacts.values[fieldId] : undefined}
        labels={editorLabels}
      />
    )
  }

  // KAN-1205 (answer 4 «A»): five figures, six with KAN-1322's «Marge» and its percent, «–» while no car has
  // one. KAN-872: «Lagerwert» and «Marge» go with their columns for a role reading without prices.
  const money = (value: string | null | undefined) => (value != null ? formatCurrencyChf(Number(value)) : '–')
  const marginSum =
    figures?.margin != null && figures.marginPercent != null
      ? t('stockList.totals.margin', { amount: money(figures.margin), percent: formatMarginPercent(figures.marginPercent) })
      : null
  const keyFigureLine = figures ? (
    <KeyFigureLine
      label={t('stockList.figures.label')}
      figures={[
        { label: t('stockList.figures.vehicles'), value: formatNumber(figures.vehicles) },
        ...(withheld.has('purchasePrice') ? [] : [{ label: t('stockList.figures.stockValue'), value: money(figures.stockValue) }]),
        { label: t('stockList.figures.prices'), value: money(figures.prices) },
        ...(withheld.has('margin') ? [] : [{ label: t('stockList.figures.margin'), value: marginSum ?? '–' }]),
        { label: t('stockList.figures.averageDays'), value: figures.averageDaysInStock != null ? formatNumber(figures.averageDaysInStock) : '–' },
        { label: t('stockList.figures.overRed'), value: formatNumber(figures.overRedDays) },
      ]}
    />
  ) : null
  // The totals row: each figure under its own column (ADR-377 (7)).
  const totals =
    figures && !customerView && figures.vehicles > 0
      ? {
          label: t('stockList.totals.label'),
          cells: {
            stockNumber: t('stockList.totals.vehicles', { count: figures.vehicles }),
            ...(figures.averageDaysInStock != null
              ? { daysInStock: t('stockList.totals.averageDays', { days: figures.averageDaysInStock }) }
              : {}),
            effectivePrice: money(figures.prices),
            ...(figures.stockValue != null ? { purchasePrice: money(figures.stockValue) } : {}),
            ...(marginSum != null ? { margin: marginSum } : {}),
          },
        }
      : undefined

  const toolbar = (
    <GridToolbar
      views={toolbarViews}
      activeViewId={customerView ? 'all' : appliedViewId ? ownViewId : standardViewId}
      onSelectView={customerView ? () => {} : selectView}
      ownViews={
        customerView
          ? undefined
          : {
              onSave: (name) =>
                setAppliedViewId(savedViews.saveView(name, { sort, columnLayout: gridPrefs.columnLayout ?? undefined, filters: predicates })),
              onSetDefault: savedViews.setDefaultView,
              onDelete: (id) => {
                savedViews.deleteView(id)
                if (appliedViewId === id) setAppliedViewId(null)
              },
            }
      }
      search={{ value: query, onChange: setQuery, placeholder: t(customerView ? 'stockList.customerView.searchPlaceholder' : 'stockList.searchPlaceholder') }}
      filter={
        customerView
          ? undefined
          : {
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
            }
      }
      switches={
        customerView
          ? undefined
          : [
              {
                id: 'keyFigures',
                label: t('stockList.figures.switch'),
                hint: t('stockList.figures.switchHint'),
                checked: keyFigures.shown,
                onChange: keyFigures.setShown,
              },
            ]
      }
      density={density}
      onDensityChange={setDensity}
      columns={customerView ? undefined : { registry: columnRegistry, layout: columnLayout, onLayoutChange: gridPrefs.setColumnLayout }}
      onRefresh={() => void refetch()}
      refreshing={isRefetching}
      labels={toolbarLabels}
    />
  )

  return (
    <Stack gap="md">
      <Group justify="space-between">
        <PageTitle>{t('stockList.title')}</PageTitle>
        <Group gap="sm">
          {scope === 'own' && (
            <Button
              variant={customerView ? 'filled' : 'default'}
              leftSection={<Presentation size={16} />}
              onClick={() => setCustomerView(!customerView)}
              aria-pressed={customerView}
            >
              {t(customerView ? 'stockList.customerView.end' : 'stockList.customerView.start')}
            </Button>
          )}
          {!customerView && <ScopeSwitchMenu scope={scope} onScopeChange={setScope} />}
          {!customerView && canAddVehicle && <AddToPipelineButton answersCreateRequest />}
        </Group>
      </Group>

      {scope === 'group' ? (
        <GroupStockGrid
          query={query}
          debouncedQuery={debouncedQuery}
          onQueryChange={setQuery}
          sort={groupSort}
          onSortChange={setGroupSort}
          filters={storedFilters}
          onFiltersChange={setPredicates}
        />
      ) : (
        <>
          {customerView ? (
            <Alert color="blue" variant="light" role="status" data-customer-view>
              {t('stockList.customerView.notice')}
            </Alert>
          ) : (
            keyFigures.shown && keyFigureLine
          )}
          <DataGrid<StockItemRead>
            columns={customerView ? customerColumns : columns}
            rows={rows}
            getRowId={(row) => row.id}
            sort={sort}
            onSortChange={setSort}
            sortableFields={sortableFields}
            density={density}
            toolbar={toolbar}
            // Every row opens the car. In «Kundenansicht» (KAN-1265 PR 14b, ruling zz) the page opens in the customer's
            // view, so nothing internal is one click away; the row menu stays off there.
            rowHref={(row) => `/stock/${row.id}`}
            rowMenuLinkLabels={customerView ? undefined : rowMenuLinkLabels}
            linkComponent={Link}
            // KAN-461: the list waits for the schema; until then it is loading,
            // never «no cars». KAN-859: a failed schema read is the list's load
            // error, and its retry reads the schema again.
            loading={!schemaFailed && (isLoading || gridSchema === undefined)}
            refetching={isRefetching && !isLoading}
            fetchingNextPage={isFetchingNextPage}
            hasNextPage={Boolean(hasNextPage)}
            onLoadMore={() => fetchNextPage()}
            error={isError || schemaFailed ? t('stockList.loadError') : null}
            onRetry={() => (schemaFailed ? void refetchSchema() : void refetch())}
            total={total}
            totalIsEstimate={totalIsEstimate}
            isFiltered={isFiltered}
            // «Kundenansicht» draws its fixed set, the user's layout untouched (ADR-092: no layout,
            // every column given).
            columnLayout={customerView ? undefined : columnLayout}
            onColumnLayoutChange={customerView ? undefined : gridPrefs.setColumnLayout}
            headingFilters={
              customerView
                ? undefined
                : {
                    columnIds: new Set(filterFields.map((f) => f.id)),
                    filteredIds: new Set(predicates.map((p) => p.fieldId)),
                    renderEditor: (columnId, onClose) => renderEditor(columnId, { onClose }),
                    labels: headingFilterLabels,
                  }
            }
            totals={totals}
            labels={{ ...dataGridLabels, sortedBy }}
            emptyState={{
              icon: <Warehouse size={24} />,
              title: t('stockList.emptyState.title'),
              // KAN-511: a reader is not told to add a car it is not offered.
              description: t(canAddVehicle && !customerView ? 'stockList.emptyState.description' : 'stockList.emptyState.descriptionReadOnly'),
              // KAN-463: the same intake as the header — the configurator.
              action: canAddVehicle && !customerView ? <AddToPipelineButton /> : undefined,
            }}
            emptyFilteredState={{
              icon: <Warehouse size={24} />,
              title: t('stockList.emptyFilteredState.title'),
              description: t('stockList.emptyFilteredState.description'),
              action: (
                <Button
                  variant="default"
                  onClick={() => {
                    setQuery('')
                    // «Kundenansicht» applies none of the seller's filters: they wait for its end.
                    if (customerView) return
                    setPredicates([])
                    setAppliedViewId(null)
                  }}
                >
                  {t('stockList.emptyFilteredState.action')}
                </Button>
              ),
            }}
            rowActions={
              customerView
                ? undefined
                : (row) => {
                    // KAN-571 / ADR-061 — the SAME builder the stock detail's header
                    // uses, so list and detail cannot drift apart. Every action needs
                    // the detail's own state (its dialogs, the configurator, the deal
                    // it starts), so the car opens right there at the action picked.
                    const openAt = (action: StockOpenAction) => () =>
                      navigate(`/stock/${row.id}`, { state: stockOpenState(action) })
                    const menu = buildStockRowMenu(
                      t,
                      row,
                      {
                        createContract: openAt('createContract'),
                        createOffer: openAt('createOffer'),
                        recordPurchase: openAt('recordPurchase'),
                        stornoPurchase: openAt('stornoPurchase'),
                        changeCondition: openAt('changeCondition'),
                        attachConfiguration: openAt('attachConfiguration'),
                        editConfiguration: openAt('editConfiguration'),
                        correctVin: openAt('correctVin'),
                        present: openAt('present'),
                        delete: openAt('delete'),
                      },
                      {
                        canCreateContract,
                        canCreateOffer,
                        canBookPurchase,
                        canChangeCondition,
                        canAttachConfiguration: canWriteStockItems && canWriteConfigurations,
                        canEditConfiguration: canWriteConfigurations,
                        canCorrectVin,
                        canDelete: canWriteStockItems,
                      },
                      row.leftStockAt ? formatDate(row.leftStockAt, locale) : null,
                    )
                    return {
                      ...menu.overflow,
                      // «Öffnen» is the list's own; «Präsentieren» (KAN-927) is the menu's.
                      navigate: [
                        {
                          label: t('stockList.rowActions.open'),
                          icon: <ExternalLink size={16} />,
                          onClick: () => navigate(`/stock/${row.id}`),
                        },
                        ...(menu.overflow.navigate ?? []),
                      ],
                    }
                  }
            }
          />
        </>
      )}
    </Stack>
  )
}
