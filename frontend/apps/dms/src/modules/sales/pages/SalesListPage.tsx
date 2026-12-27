import { useEffect, useMemo, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { Alert, Button, Group, Stack, Text } from '@mantine/core'
import { useDebouncedValue } from '@mantine/hooks'
import { useInfiniteQuery, useQueries, useQuery } from '@tanstack/react-query'
import { Copy, Handshake } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import {
  PageTitle,
  Badge as KitBadge,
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
  SalesStatusBadge,
  SalesTypeBadge,
  type SavedView,
  SelectionBar,
  type SortSpec,
  sortSpecFromQueryParam,
  sortSpecToQueryParam,
  toggleColumnVisibility,
  useSetBreadcrumb,
  PrimaryActionButton,
} from '@nexotec/ui-kit'
import { useUiPreferencesContext } from '../../../shared/UiPreferencesContext'
import { useGridPreferences } from '../../../shared/grid/useGridPreferences'
import { useFilterConditionLabels } from '../../../shared/grid/useFilterConditionLabels'
import { useGridToolbarLabels } from '../../../shared/grid/useGridToolbarLabels'
import { useFilterEditorLabels } from '../../../shared/grid/useFilterEditorLabels'
import { useGridFilterPanelLabels, useGridSortedByLabel, useHeadingFilterLabels } from '../../../shared/grid/useGridFilterLabels'
import { useSavedViews } from '../../../shared/grid/useSavedViews'
import { api } from '../../../api/client'
import { toSwissLocale, type SupportedLanguage } from '../../../i18n'
import {
  applySalesDealFilters,
  buildSalesDealFilterFields,
  translatedSalesDealStatusLabel,
  translatedSalesEntityTypeLabel,
} from '../salesOptions'
import { formatDate, formatDateOnly, formatDateTime, formatCurrencyChf } from '../../../shared/format'
import type { GridSchemaRead, SalesDealPage, SalesDealRead } from '../../../api/types'
import { MARGIN_FIGURE_MODULES, useReadsWithPrices } from '../../../auth/useReadsWithPrices'
import { defaultVisibilityOf } from '../../../shared/grid/gridDefaults'
import { shownColumns, sortableFieldsOf } from '../../../shared/grid/gridSchema'
import { useCanWrite } from '../../../auth/useCanWrite'
import { useDataGridLabels } from '../../../shared/grid/useDataGridLabels'
import { useRowMenuLinkLabels } from '../../../shared/grid/useRowMenuLinkLabels'
import { buildDealRowActions, useCancelOffer, useContractLifecycle, useCreateContractRowMenu, useOfferLifecycle, useTakeOverDeal } from '../components/dealRowMenu'
import { useSearchParamsPatch } from '../../../shared/useSearchParamsPatch'
import { parseFiltersParam } from '../../../shared/grid/filtersParam'
import { applySalesView, salesViewFromUrl, salesViewOfScope, salesViews, salesViewUrlPatch, type SalesViewId } from '../salesViews'
import { useAuth } from '../../../auth/AuthContext'

const GRID_KEY = 'sales.deals.list'
// KAN-1375 (H-11): the view «Übergaben» — by the agreed day and time (the server sorts nulls last).
const HANDOVER_VIEW_SORT: SortSpec[] = [
  { field: 'deliveryDate', direction: 'asc' },
  { field: 'deliveryTime', direction: 'asc' },
]
// The view's columns, in its default order. KAN-1376 (H-4), KAN-1378 (H-9): the marks of an overdue deposit
// and of open papers stand before the customer, so they are seen without scrolling at 1440 px; the kind,
// the same on every row here, comes after. A heading keeps the width it needs, so the order is what gives.
const HANDOVER_COLUMNS = ['number', 'deliveryDate', 'deliveryTime', 'depositOverdue', 'papersOpen', 'contactLabel', 'vehicleLabel', 'deliveryTentative']
const HANDOVER_GRID_KEY = 'sales.deals.handovers'
// KAN-1788: the number's column while a row says beside its number which cancelled contract it was found by.
const NUMBER_WIDTH_WITH_CANCELLED_CONTRACT = 330
const DEFAULT_SORT: SortSpec[] = [{ field: 'updatedAt', direction: 'desc' }]

/**
 * «Offerten & Verträge». KAN-461 PR-4c: on the list-query layer (ADR-179) — every column
 * sorts and filters server-side; which headers sort, the filter fields and the default
 * columns are the served schema's (`…/sales/deals/grid-schema`). A column keeps its id
 * (saved layouts name it) and says its schema field as `sortField`; each filter is sent as
 * `filter=field:op[:value]`, ANDed with the tab and the search. One «Offen» finds an
 * open offer and a pending contract; the status sorts in the order a deal passes it.
 * KAN-1207 (UIR-04, ADR-377): on the toolbar line — the queues are its tabs, each field filters
 * from its heading and «Filter», «Ansicht» holds the columns.
 */

export function SalesListPage() {
  // KAN-884 (ADR-104): «Neue Offerte» only for a role that may write offers.
  const canCreateOffer = useCanWrite('sales_offers')
  const { t, i18n } = useTranslation()
  const dataGridLabels = useDataGridLabels()
  const rowMenuLinkLabels = useRowMenuLinkLabels()
  const locale = toSwissLocale(i18n.language as SupportedLanguage)
  useSetBreadcrumb([t('shell.nav.sales')])
  const navigate = useNavigate()
  const { density, setDensity } = useUiPreferencesContext()
  const savedViews = useSavedViews(GRID_KEY)
  const [searchParams, patchSearchParams] = useSearchParamsPatch()
  // The tab (ADR-056: in the URL). KAN-1375 (HO-01, H-11): the view «Übergaben» — the signed
  // contracts, by the agreed handover day and time, undated last, with the handover's columns
  // first. It keeps a layout and sort of its own (ADR-414 (4)), so opening it never
  // changes the list's.
  const view: SalesViewId = salesViewFromUrl(searchParams)
  // «Meine» (Anto, 24.12.2026, answer C): the signed-in user as the responsible seller.
  const { user } = useAuth()
  const userId = user?.id ?? null
  const views = useMemo(() => salesViews(userId), [userId])
  const handovers = view === 'handovers'
  const listPrefs = useGridPreferences(GRID_KEY, { sort: DEFAULT_SORT })
  const handoverViewPrefs = useGridPreferences(HANDOVER_GRID_KEY, { sort: HANDOVER_VIEW_SORT })
  const gridPrefs = handovers ? handoverViewPrefs : listPrefs

  // The served registry: which headers sort, which fields filter, which columns show by default.
  // Fetched once; the list waits for it, so a link's sort is neither dropped nor sent unchecked meanwhile.
  const { data: gridSchema, isError: schemaFailed, refetch: refetchSchema } = useQuery({
    queryKey: ['grid-schema', 'sales-deals'],
    queryFn: () => api.get<GridSchemaRead>('/sales/deals/grid-schema'),
    staleTime: Infinity,
  })
  const sortableFields = useMemo(() => sortableFieldsOf(gridSchema), [gridSchema])
  // A sort from the URL (hand-edited, or a stale link) keeps only the fields the API sorts by.
  const sort = (searchParams.get('sort') ? sortSpecFromQueryParam(searchParams.get('sort')) : gridPrefs.sort).filter((s) =>
    sortableFields.has(s.field),
  )
  const urlPredicates = parseFiltersParam(searchParams.get('filters'))

  const updateUrl = patchSearchParams

  const setSort = (next: SortSpec[]) => {
    gridPrefs.setSort(next)
    updateUrl({ sort: sortSpecToQueryParam(next) ?? null })
  }
  const setPredicates = (next: FilterPredicate[]) => {
    updateUrl({ filters: next.length > 0 ? JSON.stringify(next) : null })
  }
  // The filter fields are the served schema's; empty until it has arrived (the list waits for it).
  const filterFields = useMemo(() => buildSalesDealFilterFields(t, gridSchema), [t, gridSchema])
  // KAN-458: a predicate from the URL or a saved view this grid does not offer is neither sent nor shown.
  const predicates = offeredPredicates(urlPredicates, filterFields)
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

  const [appliedViewId, setAppliedViewId] = useState<string | null>(null)
  // KAN-6 — this grid had no selection at all, yet the reference
  // prototype's own equivalent screen defined bulk actions on top of it
  // (unreachable, since nothing could ever be selected). Same minimal,
  // honest "copy IDs" action as Contacts'/Vehicles' own precedent —
  // proving the contract, not a real export feature this screen doesn't
  // own — now genuinely reachable because rows are actually selectable.
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set())
  const sortParam = sortSpecToQueryParam(sort)

  const { data, fetchNextPage, hasNextPage, isFetchingNextPage, isLoading, isError, refetch, isRefetching } =
    useInfiniteQuery({
      queryKey: ['sales-deals', GRID_KEY, debouncedQuery, sortParam, predicates, view, userId],
      queryFn: async ({ pageParam }: { pageParam: string | null }) => {
        const params = new URLSearchParams()
        if (debouncedQuery) params.set('q', debouncedQuery)
        if (sortParam) params.set('sort', sortParam)
        applySalesView(params, view, userId)
        applySalesDealFilters(params, predicates, filterFields)
        params.set('limit', '50')
        if (pageParam) params.set('cursor', pageParam)
        return api.get<SalesDealPage>(`/sales/deals?${params.toString()}`)
      },
      initialPageParam: null as string | null,
      getNextPageParam: (lastPage) => lastPage.nextCursor,
      // «Meine» waits for the signed-in user, so it never reads the whole list meanwhile.
      enabled: gridSchema !== undefined && (view !== 'mine' || userId !== null),
    })

  const rows = useMemo(() => data?.pages.flatMap((page) => page.items) ?? [], [data])
  const total = data?.pages[0]?.total ?? null
  const totalIsEstimate = data?.pages[0]?.totalIsEstimate ?? false
  const namesCancelledContract = rows.some((row) => row.cancelledContractNumber)

  // Each tab's count, a one-row read of its queue alone — never the current search or filters.
  const viewCounts = useQueries({
    queries: views.map((v) => ({
      queryKey: ['sales-deals', 'view-count', v.id, userId],
      queryFn: () => {
        const params = new URLSearchParams()
        applySalesView(params, v.id, userId)
        params.set('limit', '1')
        return api.get<SalesDealPage>(`/sales/deals?${params.toString()}`)
      },
    })),
    // Only the counts reach the page: a write marking every answer stale (KAN-993) re-renders
    // nothing, so a column toggle stays one grid commit (KAN-1158).
    combine: (results) => results.map((result) => (result.data ? { total: result.data.total, totalIsEstimate: result.data.totalIsEstimate } : null)),
  })

  const columns: GridColumnDef<SalesDealRead>[] = useMemo(
    () => [
      {
        id: 'number',
        header: t('salesList.columns.number'),
        cell: ({ row }) => row.original.number ?? t('salesEnums.withoutNumber'),
        meta: {
          sortField: 'number', pinned: 'left', mono: true, locked: true, fitChars: 11,
          // KAN-1788 (Anto, 2026-12-27): a cancelled contract gave its deal's row back to the offer; searched by
          // that contract's number, the row says why it is here — in the one column that is always on screen.
          ...(namesCancelledContract && {
            width: NUMBER_WIDTH_WITH_CANCELLED_CONTRACT,
            secondary: ({ cancelledContractNumber: contractNumber }) => {
              const hint = contractNumber ? t('salesList.cancelledContract', { contractNumber }) : null
              return hint && <Text span inherit ff="text" title={hint}>{hint}</Text>
            },
          }),
        },
      },
      {
        id: 'entityType',
        header: t('salesList.columns.type'),
        cell: ({ row }) => <SalesTypeBadge entityType={row.original.entityType} label={translatedSalesEntityTypeLabel(t, row.original.entityType)} />,
        meta: { sortField: 'entityType', locked: true, width: 112 },
      },
      {
        id: 'contactLabel',
        header: t('salesList.columns.contact'),
        cell: ({ row }) => row.original.contactLabel ?? '—',
        meta: { sortField: 'contactLabel', width: 200, grow: true },
      },
      {
        id: 'vehicleLabel',
        header: t('salesList.columns.vehicle'),
        cell: ({ row }) => row.original.vehicleLabel ?? '—',
        meta: { sortField: 'vehicleLabel', width: 240 },
      },
      {
        // KAN-570: the stock car's number (the live entity's KAN-157 copy) —
        // optional, hidden by default (ADR-060: a stored field is a column).
        id: 'stockItemLabel',
        header: t('salesList.columns.stockNumber'),
        cell: ({ row }) => row.original.stockItemLabel ?? '—',
        meta: { sortField: 'stockItemLabel', mono: true, fitChars: 8 },
      },
      {
        id: 'grossPrice',
        header: t('salesList.columns.grossPrice'),
        cell: ({ row }) =>
          row.original.grossPrice != null ? formatCurrencyChf(Number(row.original.grossPrice)) : '—',
        meta: { sortField: 'grossPrice', align: 'right', width: 148 },
      },
      {
        // KAN-200: the responsible seller (rule 2's label; ADR-060: a stored
        // field is a column). "—" is the unassigned queue.
        id: 'ownerLabel',
        header: t('salesList.columns.owner'),
        cell: ({ row }) => row.original.ownerLabel ?? '—',
        meta: { sortField: 'ownerLabel', width: 160 },
      },
      {
        id: 'status',
        header: t('salesList.columns.status'),
        cell: ({ row }) => (
          <SalesStatusBadge
            status={row.original.status as never}
            label={translatedSalesDealStatusLabel(t, row.original.status as never)}
          />
        ),
        meta: { sortField: 'status', width: 120 },
      },
      {
        // KAN-553 (ADR-115): the marker of a deal whose stock car changed
        // after it was priced (ADR-060: a stored field is a column). KAN-926: a car deleted
        // from stock is said instead, as the deal's own banner does.
        id: 'vehicleChanged',
        header: t('salesList.columns.vehicleChanged'),
        cell: ({ row }) =>
          row.original.vehicleRemovedFromStockAt ? (
            <KitBadge tone="warning">{t('salesList.vehicleRemovedMarker')}</KitBadge>
          ) : row.original.vehicleChangedAt ? (
            <KitBadge tone="warning">{t('salesList.vehicleChangedMarker')}</KitBadge>
          ) : null,
        meta: { sortField: 'vehicleChangedAt', width: 196 },
      },
      {
        id: 'margin',
        header: t('salesList.columns.margin'),
        cell: ({ row }) => (row.original.margin != null ? formatCurrencyChf(Number(row.original.margin)) : '—'),
        meta: { sortField: 'margin', align: 'right', width: 132 },
      },
      {
        id: 'updatedAt',
        header: t('salesList.columns.changed'),
        cell: ({ row }) => formatDate(row.original.updatedAt, locale),
        meta: { sortField: 'updatedAt', align: 'right', width: 120 },
      },
      // KAN-461 PR-4c (ADR-060): every other fact of the deal, one click away.
      {
        id: 'offerNumber',
        header: t('salesList.columns.offerNumber'),
        cell: ({ row }) => row.original.offerNumber ?? '—',
        meta: { sortField: 'offerNumber', mono: true, fitChars: 11 },
      },
      {
        id: 'contractNumber',
        header: t('salesList.columns.contractNumber'),
        cell: ({ row }) => row.original.contractNumber ?? '—',
        meta: { sortField: 'contractNumber', mono: true, fitChars: 11 },
      },
      {
        id: 'contractSignedAt',
        header: t('salesList.columns.contractSignedAt'),
        cell: ({ row }) => (row.original.contractSignedAt ? formatDateTime(row.original.contractSignedAt, locale) : '—'),
        meta: { sortField: 'contractSignedAt', align: 'right' },
      },
      {
        id: 'documentsCount',
        header: t('salesList.columns.documentsCount'),
        cell: ({ row }) => row.original.documentsCount,
        meta: { sortField: 'documentsCount', align: 'right' },
      },
      {
        // KAN-926: when the deal's car was deleted from stock.
        id: 'vehicleRemovedFromStockAt',
        header: t('salesList.columns.vehicleRemovedFromStock'),
        cell: ({ row }) =>
          row.original.vehicleRemovedFromStockAt ? formatDateTime(row.original.vehicleRemovedFromStockAt, locale) : '—',
        meta: { sortField: 'vehicleRemovedFromStockAt', align: 'right' },
      },
      // KAN-1375 (HO-01): a signed contract's agreed handover; shown in the view «Übergaben».
      {
        id: 'deliveryDate',
        header: t('salesList.columns.deliveryDate'),
        cell: ({ row }) => (row.original.deliveryDate ? formatDateOnly(row.original.deliveryDate, locale) : '—'),
        meta: { sortField: 'deliveryDate', align: 'right' },
      },
      {
        id: 'deliveryTime',
        header: t('salesList.columns.deliveryTime'),
        cell: ({ row }) => row.original.deliveryTime ?? '—',
        meta: { sortField: 'deliveryTime', align: 'right' },
      },
      {
        id: 'deliveryTentative',
        header: t('salesList.columns.deliveryTentative'),
        cell: ({ row }) =>
          row.original.deliveryDate && row.original.deliveryTentative ? (
            <KitBadge tone="warning">{t('contractDetail.handover.tentative')}</KitBadge>
          ) : null,
        meta: { sortField: 'deliveryTentative' },
      },
      // KAN-1376 (HO-02): the deposit asked for now, and whether its due day has passed.
      {
        id: 'depositAmount',
        header: t('salesList.columns.depositAmount'),
        cell: ({ row }) => (row.original.depositAmount != null ? formatCurrencyChf(row.original.depositAmount) : '—'),
        meta: { sortField: 'depositAmount', align: 'right' },
      },
      {
        id: 'depositDueDate',
        header: t('salesList.columns.depositDueDate'),
        cell: ({ row }) => (row.original.depositDueDate ? formatDateOnly(row.original.depositDueDate, locale) : '—'),
        meta: { sortField: 'depositDueDate', align: 'right' },
      },
      {
        id: 'depositOverdue',
        header: t('salesList.columns.depositOverdue'),
        cell: ({ row }) => (row.original.depositOverdue ? <KitBadge tone="warning">{t('contractDetail.deposit.overdue')}</KitBadge> : null),
        meta: { sortField: 'depositOverdue' },
      },
      // KAN-1378 (HO-04): a point of the signed contract's registration («Einlösung») is still open.
      {
        id: 'papersOpen',
        header: t('salesList.columns.papersOpen'),
        cell: ({ row }) => (row.original.papersOpen ? <KitBadge tone="warning">{t('contractDetail.registration.papersOpen')}</KitBadge> : null),
        meta: { sortField: 'papersOpen' },
      },
      {
        id: 'createdAt',
        header: t('salesList.columns.createdAt'),
        cell: ({ row }) => formatDateTime(row.original.createdAt, locale),
        meta: { sortField: 'createdAt', align: 'right' },
      },
    ],
    [t, locale, namesCancelledContract]
  )

  // Each column's header sorts only when the served schema sorts its field, and shows by default as
  // the schema says, its bundled copy until the served one answers (KAN-946); the rest is one click
  // away (ADR-060).
  const marginShown = useReadsWithPrices(...MARGIN_FIGURE_MODULES)
  const servedColumns: GridColumnDef<SalesDealRead>[] = useMemo(() => {
    const defaults = defaultVisibilityOf(gridSchema, '/v1/sales/deals')
    // In the view «Übergaben» its own columns come first and show by default (a user's saved layout wins).
    const ordered = handovers
      ? [
          ...HANDOVER_COLUMNS.flatMap((id) => columns.filter((c) => c.id === id)),
          ...columns.filter((c) => !HANDOVER_COLUMNS.includes(String(c.id))),
        ]
      : columns
    // KAN-872: a withheld margin has no column.
    return shownColumns(ordered, gridSchema, marginShown ? [] : ['margin']).map((c) => {
      const field = c.meta?.sortField
      return {
        ...c,
        meta: {
          ...c.meta,
          sortField: field && sortableFields.has(field) ? field : undefined,
          defaultVisible:
            Boolean(c.meta?.locked) ||
            (handovers && HANDOVER_COLUMNS.includes(String(c.id))) ||
            (field !== undefined && (defaults.get(field) ?? false)),
        },
      }
    })
  }, [columns, gridSchema, sortableFields, handovers, marginShown])
  const columnRegistry: ColumnRegistryEntry[] = useMemo(
    () =>
      servedColumns.map((c) => ({
        id: String(c.id),
        label: typeof c.header === 'string' ? c.header : String(c.id),
        defaultVisible: c.meta?.defaultVisible ?? true,
        locked: c.meta?.locked,
      })),
    [servedColumns]
  )
  // A user with no saved layout sees the documented default subset, the
  // rest one click away (ADR-060): DataGrid without a layout would render
  // every column, defaultVisible ignored (KAN-361). Panel and grid read
  // this one value.
  const columnLayout = useMemo(
    () => gridPrefs.columnLayout ?? defaultColumnLayout(columnRegistry),
    [gridPrefs.columnLayout, columnRegistry]
  )
  const conditionLabels = useFilterConditionLabels()
  const toolbarLabels = useGridToolbarLabels()
  const editorLabels = useFilterEditorLabels()
  const filterPanelLabels = useGridFilterPanelLabels()
  const headingFilterLabels = useHeadingFilterLabels()
  const sortedBy = useGridSortedByLabel()

  const isFiltered = debouncedQuery.length > 0 || predicates.length > 0

  // A column names its schema field (`meta.sortField`, as stored layouts name the column by its id):
  // a heading's sign opens that field's filter, and a field's filter knows its column.
  const fieldOfColumn = useMemo(
    () => new Map(columns.flatMap((c) => (c.meta?.sortField ? [[String(c.id), c.meta.sortField] as const] : []))),
    [columns]
  )
  const columnOfField = useMemo(() => new Map([...fieldOfColumn].map(([column, field]) => [field, column])), [fieldOfColumn])
  const filterFieldIds = useMemo(() => new Set(filterFields.map((f) => f.id)), [filterFields])

  // An own view opens the tab it was saved on (its `scope`), else «Alle», and writes its layout and
  // sort to that tab's own preferences — «Übergaben» keeps its own (ADR-414 (4)).
  const applyOwnView = (own: SavedView) => {
    setAppliedViewId(own.id)
    const target = salesViewOfScope(own.snapshot.scope) ?? 'all'
    const prefs = target === 'handovers' ? handoverViewPrefs : listPrefs
    if (own.snapshot.sort) prefs.setSort(own.snapshot.sort)
    if (own.snapshot.columnLayout) prefs.setColumnLayout(own.snapshot.columnLayout)
    updateUrl({
      ...salesViewUrlPatch(target),
      sort: own.snapshot.sort ? (sortSpecToQueryParam(own.snapshot.sort) ?? null) : null,
      filters: own.snapshot.filters && own.snapshot.filters.length > 0 ? JSON.stringify(own.snapshot.filters) : null,
    })
  }
  // ADR-102: an own view whose filters the grid narrowed is not the one shown — no tab is current.
  const appliedView = savedViews.views.find((v) => v.id === appliedViewId)
  // ADR-416: so is one saved on a tab this list no longer has (it opens «Alle»).
  const ownViewId =
    appliedView &&
    salesViewOfScope(appliedView.snapshot.scope) !== null &&
    offeredPredicates(appliedView.snapshot.filters ?? [], filterFields).length === (appliedView.snapshot.filters ?? []).length
      ? appliedView.id
      : null
  const toolbarViews: GridToolbarView[] = [
    ...views.map((v, i) => ({
      id: v.id,
      label: t(`salesList.views.${v.id}`),
      count: viewCounts[i]?.total ?? null,
      countIsEstimate: viewCounts[i]?.totalIsEstimate ?? false,
    })),
    ...savedViews.views.map((own) => ({ id: own.id, label: own.name, own: true, isDefault: own.isDefault })),
  ]
  const selectView = (id: string) => {
    const standard = views.find((v) => v.id === id)
    if (standard) {
      setAppliedViewId(null)
      updateUrl(salesViewUrlPatch(standard.id))
      return
    }
    const own = savedViews.views.find((v) => v.id === id)
    if (own) applyOwnView(own)
  }

  /** The one filter editor (ADR-377 (2)) for a field, as a heading's sign and «Filter» open it. */
  const renderEditor = (fieldId: string, nav: { onClose: () => void; onBack?: () => void }) => {
    const field = filterFields.find((f) => f.id === fieldId)
    if (!field) return null
    const columnId = columnOfField.get(fieldId)
    const entry = columnRegistry.find((e) => e.id === columnId)
    const shown = Boolean(columnId) && !columnLayout.hidden.includes(columnId as string)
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
                gridPrefs.setColumnLayout(toggleColumnVisibility(columnLayout, entry.id, false, Boolean(entry.auto)))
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
        onSave: (name) =>
          // The queue it is saved on is part of the view: opened again, it shows these rows (KAN-1181).
          setAppliedViewId(
            savedViews.saveView(name, {
              sort,
              columnLayout: gridPrefs.columnLayout ?? undefined,
              filters: predicates,
              ...(view === 'all' ? {} : { scope: view }),
            }),
          ),
        onSetDefault: savedViews.setDefaultView,
        onDelete: (id) => {
          savedViews.deleteView(id)
          if (appliedViewId === id) setAppliedViewId(null)
        },
      }}
      search={{ value: query, onChange: setQuery, placeholder: t('salesList.searchPlaceholder') }}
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
      onRefresh={() => void refetch()}
      refreshing={isRefetching}
      selection={{ count: selectedIds.size, onClear: () => setSelectedIds(new Set()) }}
      labels={toolbarLabels}
    />
  )

  // KAN-405: «Übernehmen» — the deal's one definition, shared with the
  // offer and contract detail overflows (ADR-061).
  const takeOver = useTakeOverDeal()
  const canCreateContract = useCanWrite('sales_contracts')
  const contractFromOffer = useCreateContractRowMenu()
  // KAN-928 PR-2 — «Wieder öffnen» / «Löschen» on a cancelled offer's row.
  const canWriteOffers = useCanWrite('sales_offers')
  const offerLifecycle = useOfferLifecycle()
  // KAN-944 — «Offerte stornieren» on a draft or sent offer's row.
  const offerCancel = useCancelOffer()
  // KAN-928 — «Wieder öffnen» on a cancelled contract's row.
  const contractLifecycle = useContractLifecycle()
  const takeOverRow = (row: SalesDealRead) =>
    void takeOver.takeOver(row.entityType, row.entityType === 'contract' ? (row.contractId ?? row.id) : (row.offerId ?? row.id))

  const rowHref = (row: SalesDealRead) =>
    row.entityType === 'contract' ? `/sales/contracts/${row.contractId}` : `/sales/offers/${row.offerId ?? row.id}`

  return (
    <Stack gap="md">
      <Group justify="space-between">
        <PageTitle>{t('salesList.title')}</PageTitle>
        {canCreateOffer && (
          <PrimaryActionButton component={Link} to="/sales/offers/new">
            {t('salesList.newOffer')}
          </PrimaryActionButton>
        )}
      </Group>

      {takeOver.error && (
        <Alert color="red" role="alert" withCloseButton closeButtonLabel={t('common.dismiss')} onClose={takeOver.clearError}>
          {takeOver.error}
        </Alert>
      )}
      {contractFromOffer.error && (
        <Alert color="red" role="alert" withCloseButton closeButtonLabel={t('common.dismiss')} onClose={contractFromOffer.clearError}>
          {contractFromOffer.error}
        </Alert>
      )}
      {offerLifecycle.error && (
        <Alert color="red" role="alert" withCloseButton closeButtonLabel={t('common.dismiss')} onClose={offerLifecycle.clearError}>
          {offerLifecycle.error}
        </Alert>
      )}
      {contractLifecycle.error && (
        <Alert color="red" role="alert" withCloseButton closeButtonLabel={t('common.dismiss')} onClose={contractLifecycle.clearError}>
          {contractLifecycle.error}
        </Alert>
      )}
      {offerLifecycle.dialog}
      {offerCancel.dialog}

      {selectedIds.size > 0 && (
        <SelectionBar
          count={selectedIds.size}
          onClear={() => setSelectedIds(new Set())}
          countLabel={(n) => t('salesList.selection.count', { count: n })}
          clearLabel={t('salesList.selection.clear')}
          actions={[
            {
              label: t('salesList.selection.copyIds'),
              icon: <Copy size={14} />,
              onClick: () => navigator.clipboard.writeText([...selectedIds].join(', ')),
            },
          ]}
        />
      )}

        <DataGrid<SalesDealRead>
          columns={servedColumns}
          rows={rows}
          getRowId={(row) => row.id}
          sort={sort}
          onSortChange={setSort}
          density={density}
          toolbar={toolbar}
          rowHref={rowHref}
          rowMenuLinkLabels={rowMenuLinkLabels}
          linkComponent={Link}
          selection={{
            selectedIds,
            onSelectionChange: setSelectedIds,
            selectAllLabel: t('common.selectAllLabel'),
            selectRowLabel: (row) => t('common.selectRowLabel', { label: [row.number, row.contactLabel].filter(Boolean).join(' · ') }),
          }}
          // A failed schema read is said, never an endless skeleton (as the workshop orders, KAN-848).
          loading={!schemaFailed && (isLoading || gridSchema === undefined)}
          refetching={isRefetching && !isLoading}
          fetchingNextPage={isFetchingNextPage}
          hasNextPage={Boolean(hasNextPage)}
          onLoadMore={() => fetchNextPage()}
          error={isError || schemaFailed ? t('salesList.loadError') : null}
          onRetry={() => (schemaFailed ? void refetchSchema() : void refetch())}
          total={total}
          totalIsEstimate={totalIsEstimate}
          isFiltered={isFiltered}
          columnLayout={columnLayout}
          onColumnLayoutChange={gridPrefs.setColumnLayout}
          headingFilters={{
            columnIds: new Set([...fieldOfColumn].filter(([, field]) => filterFieldIds.has(field)).map(([column]) => column)),
            filteredIds: new Set(predicates.flatMap((p) => (columnOfField.has(p.fieldId) ? [columnOfField.get(p.fieldId) as string] : []))),
            renderEditor: (columnId, onClose) => renderEditor(fieldOfColumn.get(columnId) ?? columnId, { onClose }),
            labels: headingFilterLabels,
          }}
          labels={{ ...dataGridLabels, sortedBy }}
          emptyState={{
            icon: <Handshake size={24} />,
            title: t('salesList.emptyState.title'),
            description: t('salesList.emptyState.description'),
            action: canCreateOffer ? (
              <Button component={Link} to="/sales/offers/new">
                {t('salesList.newOffer')}
              </Button>
            ) : undefined,
          }}
          emptyFilteredState={{
            icon: <Handshake size={24} />,
            title: t('salesList.emptyFilteredState.title'),
            description: t('salesList.emptyFilteredState.description'),
            action: (
              <Button
                variant="default"
                onClick={() => {
                  setQuery('')
                  setPredicates([])
                  setAppliedViewId(null)
                }}
              >
                {t('salesList.emptyFilteredState.action')}
              </Button>
            ),
          }}
          rowActions={(row) =>
            // KAN-953: the deal row menu's one definition, shared with the embedded deals grid.
            buildDealRowActions(t, row, {
              currentUserId: takeOver.currentUserId,
              onOpen: () => navigate(rowHref(row)),
              onTakeOver: () => takeOverRow(row),
              canCreateContract,
              creatingContract: contractFromOffer.pendingOfferId === row.offerId,
              onCreateContract: (offerId) => void contractFromOffer.create(offerId),
              canWriteOffers,
              offerLifecycleBusy: offerLifecycle.pendingOfferId === row.offerId,
              onReopenOffer: (offerId) => void offerLifecycle.reopen(offerId),
              onDeleteOffer: (offerId) => offerLifecycle.askDelete(offerId, row.number),
              cancellingOffer: offerCancel.pendingOfferId === row.offerId,
              onCancelOffer: (offerId) => offerCancel.askCancel(offerId, row.number),
              canWriteContracts: canCreateContract,
              contractLifecycleBusy: contractLifecycle.pendingContractId === row.contractId,
              onReopenContract: (contractId) => void contractLifecycle.reopen(contractId),
            })
          }
        />
    </Stack>
  )
}
