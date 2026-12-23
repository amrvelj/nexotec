import { useEffect, useMemo, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { Alert, Button, Group, Stack, Title } from '@mantine/core'
import { useDebouncedValue } from '@mantine/hooks'
import { useInfiniteQuery, useQuery } from '@tanstack/react-query'
import { Copy, Handshake } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import {
  ActionBar,
  Badge as KitBadge,
  ColumnConfigPanel,
  type ColumnRegistryEntry,
  DataGrid,
  defaultColumnLayout,
  type FilterPredicate,
  type GridColumnDef,
  offeredPredicates,
  OverviewShellRegion,
  SalesStatusBadge,
  SalesTypeBadge,
  type SavedView,
  SelectionBar,
  type SortSpec,
  sortSpecFromQueryParam,
  sortSpecToQueryParam,
  useSetBreadcrumb,
  ViewsAndFilters,
  PrimaryActionButton,
} from '@nexotec/ui-kit'
import { useUiPreferencesContext } from '../../../hooks/UiPreferencesContext'
import { useGridPreferences } from '../../../hooks/useGridPreferences'
import { useColumnPanelLabels } from '../../../hooks/useColumnPanelLabels'
import { useViewsAndFiltersLabels } from '../../../hooks/useViewsAndFiltersLabels'
import { useSavedViews } from '../../../hooks/useSavedViews'
import { api } from '../../../api/client'
import { toSwissLocale, type SupportedLanguage } from '../../../i18n'
import {
  applySalesDealFilters,
  buildSalesDealFilterFields,
  translatedSalesDealStatusLabel,
  translatedSalesEntityTypeLabel,
} from '../salesOptions'
import { formatDate, formatDateOnly, formatDateTime, formatCurrencyChf } from '../../../utils/format'
import type { GridSchemaRead, SalesDealPage, SalesDealRead } from '../../../api/types'
import { sortableFieldsOf } from '../../../shared/gridSchema'
import { useActionBarLabels } from '../../../hooks/useActionBarLabels'
import { useCanWrite } from '../../../auth/useCanWrite'
import { useDataGridLabels } from '../../../hooks/useDataGridLabels'
import { useRowMenuLinkLabels } from '../../../hooks/useRowMenuLinkLabels'
import { buildDealRowActions, useCancelOffer, useContractLifecycle, useCreateContractRowMenu, useOfferLifecycle, useTakeOverDeal } from '../components/dealRowMenu'
import { useSearchParamsPatch } from '../../../shared/useSearchParamsPatch'
import { parseFiltersParam } from '../../../shared/filtersParam'

const GRID_KEY = 'sales.deals.list'
// KAN-1375 (H-11): the view «Übergaben» — by the agreed day and time (the server sorts nulls last).
const HANDOVER_VIEW_SORT: SortSpec[] = [
  { field: 'deliveryDate', direction: 'asc' },
  { field: 'deliveryTime', direction: 'asc' },
]
const HANDOVER_COLUMNS = ['deliveryDate', 'deliveryTime', 'deliveryTentative']
const DEFAULT_SORT: SortSpec[] = [{ field: 'updatedAt', direction: 'desc' }]

type DealTypeFilter = 'all' | 'offer' | 'contract'


/**
 * «Offerten & Verträge». KAN-461 PR-4c: on the list-query layer (ADR-179) — every column
 * sorts and filters server-side; which headers sort, the filter fields and the default
 * columns are the served schema's (`…/sales/deals/grid-schema`). A column keeps its id
 * (saved layouts name it) and says its schema field as `sortField`; each filter is sent as
 * `filter=field:op[:value]`, ANDed with the chips and the search. One «Offen» finds an
 * open offer and a pending contract; the status sorts in the order a deal passes it.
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
  const gridPrefs = useGridPreferences(GRID_KEY, { sort: DEFAULT_SORT })
  const savedViews = useSavedViews(GRID_KEY)
  const [searchParams, patchSearchParams] = useSearchParamsPatch()

  // The served registry: which headers sort, which fields filter, which columns show by default.
  // Fetched once; the list waits for it, so a link's sort is neither dropped nor sent unchecked meanwhile.
  const { data: gridSchema, isError: schemaFailed, refetch: refetchSchema } = useQuery({
    queryKey: ['grid-schema', 'sales-deals'],
    queryFn: () => api.get<GridSchemaRead>('/sales/deals/grid-schema'),
    staleTime: Infinity,
  })
  const sortableFields = useMemo(() => sortableFieldsOf(gridSchema), [gridSchema])
  // A sort from the URL (hand-edited, or a stale link) keeps only the fields the API sorts by.
  // KAN-1375 (HO-01, H-11): the view «Übergaben» — the signed contracts, by the agreed handover
  // day and time, undated last, with the handover's columns shown. One more key in the URL.
  const handovers = searchParams.get('view') === 'handovers'
  const sort = (
    searchParams.get('sort')
      ? sortSpecFromQueryParam(searchParams.get('sort'))
      : handovers
        ? HANDOVER_VIEW_SORT
        : gridPrefs.sort
  ).filter((s) => sortableFields.has(s.field))
  const urlPredicates = parseFiltersParam(searchParams.get('filters'))
  // § ADR-056 — search/sort/type-filter are the shareable-URL slice; the
  // reference prototype's own "Alle/Offerten/Verträge" chips are a single
  // equality predicate, not a general filter expression, so they live
  // directly in the URL rather than through ViewsAndFilters' predicate list.
  const dealType = (searchParams.get('type') as DealTypeFilter | null) ?? 'all'
  // KAN-200 (FR-A-37): the unassigned queue — deals whose seller left and
  // were handed to nobody — is one more equality predicate in the URL.
  const unassigned = searchParams.get('owner') === 'unassigned'
  // KAN-553 (ADR-115): deals whose stock car changed after they were priced —
  // one more equality predicate in the URL, applied by the server.
  const vehicleChanged = searchParams.get('vehicle') === 'changed'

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
      queryKey: ['sales-deals', GRID_KEY, debouncedQuery, sortParam, predicates, dealType, unassigned, vehicleChanged, handovers],
      queryFn: async ({ pageParam }: { pageParam: string | null }) => {
        const params = new URLSearchParams()
        if (debouncedQuery) params.set('q', debouncedQuery)
        if (sortParam) params.set('sort', sortParam)
        if (dealType !== 'all') params.set('entityType', dealType)
        if (unassigned) params.set('unassigned', 'true')
        if (vehicleChanged) params.set('vehicleChanged', 'true')
        if (handovers) params.set('handovers', 'true')
        applySalesDealFilters(params, predicates, filterFields)
        params.set('limit', '50')
        if (pageParam) params.set('cursor', pageParam)
        return api.get<SalesDealPage>(`/sales/deals?${params.toString()}`)
      },
      initialPageParam: null as string | null,
      getNextPageParam: (lastPage) => lastPage.nextCursor,
      enabled: gridSchema !== undefined,
    })

  const rows = useMemo(() => data?.pages.flatMap((page) => page.items) ?? [], [data])
  const total = data?.pages[0]?.total ?? null
  const totalIsEstimate = data?.pages[0]?.totalIsEstimate ?? false

  // Unfiltered totals for the chip counters — the reference prototype's
  // own "Alle 34 / Offerten 19 / Verträge 15" always reflects the full set,
  // never the current search/sort.
  const { data: allData } = useInfiniteQuery({
    queryKey: ['sales-deals-counts', GRID_KEY],
    queryFn: async () => api.get<SalesDealPage>('/sales/deals?limit=1'),
    initialPageParam: null as string | null,
    getNextPageParam: () => undefined,
  })
  const totalAll = allData?.pages[0]?.total ?? null

  const columns: GridColumnDef<SalesDealRead>[] = useMemo(
    () => [
      {
        id: 'number',
        header: t('salesList.columns.number'),
        cell: ({ row }) => row.original.number,
        meta: { sortField: 'number', pinned: 'left', mono: true, locked: true },
      },
      {
        id: 'entityType',
        header: t('salesList.columns.type'),
        cell: ({ row }) => <SalesTypeBadge entityType={row.original.entityType} label={translatedSalesEntityTypeLabel(t, row.original.entityType)} />,
        meta: { sortField: 'entityType', locked: true },
      },
      {
        id: 'contactLabel',
        header: t('salesList.columns.contact'),
        cell: ({ row }) => row.original.contactLabel ?? '—',
        meta: { sortField: 'contactLabel' },
      },
      {
        id: 'vehicleLabel',
        header: t('salesList.columns.vehicle'),
        cell: ({ row }) => row.original.vehicleLabel ?? '—',
        meta: { sortField: 'vehicleLabel' },
      },
      {
        // KAN-570: the stock car's number (the live entity's KAN-157 copy) —
        // optional, hidden by default (ADR-060: a stored field is a column).
        id: 'stockItemLabel',
        header: t('salesList.columns.stockNumber'),
        cell: ({ row }) => row.original.stockItemLabel ?? '—',
        meta: { sortField: 'stockItemLabel', mono: true },
      },
      {
        id: 'grossPrice',
        header: t('salesList.columns.grossPrice'),
        cell: ({ row }) =>
          row.original.grossPrice != null ? formatCurrencyChf(Number(row.original.grossPrice)) : '—',
        meta: { sortField: 'grossPrice', align: 'right' },
      },
      {
        // KAN-200: the responsible seller (rule 2's label; ADR-060: a stored
        // field is a column). "—" is the unassigned queue.
        id: 'ownerLabel',
        header: t('salesList.columns.owner'),
        cell: ({ row }) => row.original.ownerLabel ?? '—',
        meta: { sortField: 'ownerLabel' },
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
        meta: { sortField: 'status' },
      },
      {
        // KAN-553 (ADR-115): the marker of a deal whose stock car changed
        // after it was priced (ADR-060: a stored field is a column).
        id: 'vehicleChanged',
        header: t('salesList.columns.vehicleChanged'),
        cell: ({ row }) =>
          row.original.vehicleChangedAt ? (
            <KitBadge tone="warning">{t('salesList.vehicleChangedMarker')}</KitBadge>
          ) : null,
        meta: { sortField: 'vehicleChangedAt' },
      },
      {
        id: 'margin',
        header: t('salesList.columns.margin'),
        cell: ({ row }) => (row.original.margin != null ? formatCurrencyChf(Number(row.original.margin)) : '—'),
        meta: { sortField: 'margin', align: 'right' },
      },
      {
        id: 'updatedAt',
        header: t('salesList.columns.changed'),
        cell: ({ row }) => formatDate(row.original.updatedAt, locale),
        meta: { sortField: 'updatedAt', align: 'right' },
      },
      // KAN-461 PR-4c (ADR-060): every other fact of the deal, one click away.
      {
        id: 'offerNumber',
        header: t('salesList.columns.offerNumber'),
        cell: ({ row }) => row.original.offerNumber ?? '—',
        meta: { sortField: 'offerNumber', mono: true },
      },
      {
        id: 'contractNumber',
        header: t('salesList.columns.contractNumber'),
        cell: ({ row }) => row.original.contractNumber ?? '—',
        meta: { sortField: 'contractNumber', mono: true },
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
      {
        id: 'createdAt',
        header: t('salesList.columns.createdAt'),
        cell: ({ row }) => formatDateTime(row.original.createdAt, locale),
        meta: { sortField: 'createdAt', align: 'right' },
      },
    ],
    [t, locale]
  )

  // Each column's header sorts only when the served schema sorts its field (a withheld margin does
  // not, ADR-370), and shows by default as the schema says; the rest is one click away (ADR-060).
  const servedColumns: GridColumnDef<SalesDealRead>[] = useMemo(() => {
    const served = new Map((gridSchema?.fields ?? []).map((f) => [f.field, f]))
    return columns.map((c) => {
      const field = c.meta?.sortField ? served.get(c.meta.sortField) : undefined
      return {
        ...c,
        meta: {
          ...c.meta,
          sortField: field?.sortable ? c.meta?.sortField : undefined,
          defaultVisible: Boolean(c.meta?.locked) || (field?.defaultVisible ?? false),
        },
      }
    })
  }, [columns, gridSchema])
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
  // KAN-1375: the view «Übergaben» shows the handover's columns — from the chip or a shared link,
  // and again when the stored layout arrives from the server (it wins over the local mirror) —
  // as applying a saved view sets its layout. Outside the view the user's layout stands.
  const hidesHandoverColumns = columnLayout.hidden.some((id) => HANDOVER_COLUMNS.includes(id))
  // Only once the served schema is in: before it every column reads as hidden by default, and
  // that layout must never be stored as the user's.
  const schemaLoaded = gridSchema !== undefined
  useEffect(() => {
    if (handovers && schemaLoaded && hidesHandoverColumns) {
      // Shown beside the car, where the view is read, not at the far right end.
      const rest = columnLayout.order.filter((id) => !HANDOVER_COLUMNS.includes(id))
      const at = rest.indexOf('vehicleLabel') + 1 || rest.length
      gridPrefs.setColumnLayout({
        ...columnLayout,
        order: [...rest.slice(0, at), ...HANDOVER_COLUMNS, ...rest.slice(at)],
        hidden: columnLayout.hidden.filter((id) => !HANDOVER_COLUMNS.includes(id)),
      })
    }
    // The layout is read when the columns are hidden, so the write keeps the rest of it.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [handovers, schemaLoaded, hidesHandoverColumns])
  const columnPanelLabels = useColumnPanelLabels()
  const viewsAndFiltersLabels = useViewsAndFiltersLabels()
  const actionBarLabels = useActionBarLabels()

  const isFiltered = debouncedQuery.length > 0 || predicates.length > 0
  const currentViewName = (appliedViewId && savedViews.views.find((v) => v.id === appliedViewId)?.name) || t('salesList.allDealsView')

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
        <Title order={2}>{t('salesList.title')}</Title>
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

      <Group gap="xs">
        <Button variant={dealType === 'all' ? 'filled' : 'default'} size="xs" onClick={() => updateUrl({ type: null })}>
          {t('salesList.chips.all')} {totalAll ?? ''}
        </Button>
        <Button
          variant={dealType === 'offer' ? 'filled' : 'default'}
          size="xs"
          onClick={() => updateUrl({ type: 'offer' })}
        >
          {t('salesList.chips.offers')}
        </Button>
        <Button
          variant={dealType === 'contract' ? 'filled' : 'default'}
          size="xs"
          onClick={() => updateUrl({ type: 'contract' })}
        >
          {t('salesList.chips.contracts')}
        </Button>
        <Button
          variant={unassigned ? 'filled' : 'default'}
          size="xs"
          onClick={() => updateUrl({ owner: unassigned ? null : 'unassigned' })}
        >
          {t('salesList.chips.unassigned')}
        </Button>
        <Button
          variant={vehicleChanged ? 'filled' : 'default'}
          size="xs"
          onClick={() => updateUrl({ vehicle: vehicleChanged ? null : 'changed' })}
        >
          {t('salesList.chips.vehicleChanged')}
        </Button>
        <Button
          variant={handovers ? 'filled' : 'default'}
          size="xs"
          onClick={() => updateUrl({ view: handovers ? null : 'handovers' })}
        >
          {t('salesList.chips.handovers')}
        </Button>
      </Group>

      <OverviewShellRegion
        header={<div />}
        actionBar={
          <>
            <ActionBar
              labels={actionBarLabels}
              searchValue={query}
              onSearchChange={setQuery}
              selection={{ count: selectedIds.size, onClear: () => setSelectedIds(new Set()) }}
              searchPlaceholder={t('salesList.searchPlaceholder')}
              density={density}
              onDensityChange={setDensity}
              onRefresh={() => refetch()}
              refreshing={isRefetching}
              filterSlot={
                <ViewsAndFilters
                  labels={viewsAndFiltersLabels}
                  currentViewName={currentViewName}
                  views={savedViews.views}
                  onApplyView={(view: SavedView) => {
                    setAppliedViewId(view.id)
                    if (view.snapshot.sort) setSort(view.snapshot.sort)
                    if (view.snapshot.columnLayout) gridPrefs.setColumnLayout(view.snapshot.columnLayout)
                    if (view.snapshot.filters) setPredicates(view.snapshot.filters)
                  }}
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
          </>
        }
      >
        <DataGrid<SalesDealRead>
          columns={servedColumns}
          rows={rows}
          getRowId={(row) => row.id}
          sort={sort}
          onSortChange={setSort}
          density={density}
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
          labels={dataGridLabels}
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
      </OverviewShellRegion>
    </Stack>
  )
}
