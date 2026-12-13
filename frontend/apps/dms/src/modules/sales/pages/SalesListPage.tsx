import { useEffect, useMemo, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { Alert, Button, Group, Stack, Title } from '@mantine/core'
import { useDebouncedValue } from '@mantine/hooks'
import { useInfiniteQuery } from '@tanstack/react-query'
import { Copy, Handshake } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import {
  ActionBar,
  Badge as KitBadge,
  ColumnConfigPanel,
  type ColumnRegistryEntry,
  DataGrid,
  defaultColumnLayout,
  type GridColumnDef,
  OverviewShellRegion,
  SalesStatusBadge,
  SalesTypeBadge,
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
import { translatedSalesDealStatusLabel, translatedSalesEntityTypeLabel } from '../salesOptions'
import { formatDate, formatCurrencyChf } from '../../../utils/format'
import type { SalesDealPage, SalesDealRead } from '../../../api/types'
import { useActionBarLabels } from '../../../hooks/useActionBarLabels'
import { useCanWrite } from '../../../auth/useCanWrite'
import { useDataGridLabels } from '../../../hooks/useDataGridLabels'
import { buildDealRowActions, useCancelOffer, useContractLifecycle, useCreateContractRowMenu, useOfferLifecycle, useTakeOverDeal } from '../components/dealRowMenu'
import { useSearchParamsPatch } from '../../../shared/useSearchParamsPatch'

const GRID_KEY = 'sales.deals.list'
const DEFAULT_SORT: SortSpec[] = [{ field: 'updatedAt', direction: 'desc' }]

type DealTypeFilter = 'all' | 'offer' | 'contract'

export function SalesListPage() {
  // KAN-884 (ADR-104): «Neue Offerte» only for a role that may write offers.
  const canCreateOffer = useCanWrite('sales_offers')
  const { t, i18n } = useTranslation()
  const dataGridLabels = useDataGridLabels()
  const locale = toSwissLocale(i18n.language as SupportedLanguage)
  useSetBreadcrumb([t('shell.nav.sales')])
  const navigate = useNavigate()
  const { density, setDensity } = useUiPreferencesContext()
  const gridPrefs = useGridPreferences(GRID_KEY, { sort: DEFAULT_SORT })
  const savedViews = useSavedViews(GRID_KEY)
  const [searchParams, patchSearchParams] = useSearchParamsPatch()

  const sort = searchParams.get('sort') ? sortSpecFromQueryParam(searchParams.get('sort')) : gridPrefs.sort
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
      queryKey: ['sales-deals', GRID_KEY, debouncedQuery, sortParam, dealType, unassigned, vehicleChanged],
      queryFn: async ({ pageParam }: { pageParam: string | null }) => {
        const params = new URLSearchParams()
        if (debouncedQuery) params.set('q', debouncedQuery)
        if (sortParam) params.set('sort', sortParam)
        if (dealType !== 'all') params.set('entityType', dealType)
        if (unassigned) params.set('unassigned', 'true')
        if (vehicleChanged) params.set('vehicleChanged', 'true')
        params.set('limit', '50')
        if (pageParam) params.set('cursor', pageParam)
        return api.get<SalesDealPage>(`/sales/deals?${params.toString()}`)
      },
      initialPageParam: null as string | null,
      getNextPageParam: (lastPage) => lastPage.nextCursor,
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
        meta: { locked: true },
      },
      {
        id: 'contactLabel',
        header: t('salesList.columns.contact'),
        cell: ({ row }) => row.original.contactLabel ?? '—',
      },
      {
        id: 'vehicleLabel',
        header: t('salesList.columns.vehicle'),
        cell: ({ row }) => row.original.vehicleLabel ?? '—',
      },
      {
        // KAN-570: the stock car's number (the live entity's KAN-157 copy) —
        // optional, hidden by default (ADR-060: a stored field is a column).
        id: 'stockItemLabel',
        header: t('salesList.columns.stockNumber'),
        cell: ({ row }) => row.original.stockItemLabel ?? '—',
        meta: { sortField: 'stockItemLabel', mono: true, defaultVisible: false },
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
      },
      {
        id: 'margin',
        header: t('salesList.columns.margin'),
        cell: ({ row }) => (row.original.margin != null ? formatCurrencyChf(Number(row.original.margin)) : '—'),
        meta: { align: 'right' },
      },
      {
        id: 'updatedAt',
        header: t('salesList.columns.changed'),
        cell: ({ row }) => formatDate(row.original.updatedAt, locale),
        meta: { sortField: 'updatedAt', align: 'right' },
      },
    ],
    [t, locale]
  )

  const columnRegistry: ColumnRegistryEntry[] = useMemo(
    () =>
      columns.map((c) => ({
        id: String(c.id),
        label: typeof c.header === 'string' ? c.header : String(c.id),
        defaultVisible: c.meta?.defaultVisible ?? true,
        locked: c.meta?.locked,
      })),
    [columns]
  )
  // A user with no saved layout sees the documented default subset, the
  // rest one click away (ADR-060): DataGrid without a layout would render
  // every column, defaultVisible ignored (KAN-361). Panel and grid read
  // this one value.
  const columnLayout = useMemo(
    () => gridPrefs.columnLayout ?? defaultColumnLayout(columnRegistry),
    [gridPrefs.columnLayout, columnRegistry]
  )
  const columnPanelLabels = useColumnPanelLabels()
  const viewsAndFiltersLabels = useViewsAndFiltersLabels()
  const actionBarLabels = useActionBarLabels()

  const isFiltered = debouncedQuery.length > 0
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
                  onApplyView={(view) => {
                    setAppliedViewId(view.id)
                    if (view.snapshot.sort) setSort(view.snapshot.sort)
                    if (view.snapshot.columnLayout) gridPrefs.setColumnLayout(view.snapshot.columnLayout)
                  }}
                  onSaveCurrentAsView={(name) =>
                    savedViews.saveView(name, { sort, columnLayout: gridPrefs.columnLayout ?? undefined, filters: [] })
                  }
                  onDeleteView={savedViews.deleteView}
                  onSetDefaultView={savedViews.setDefaultView}
                  fields={[]}
                  predicates={[]}
                  onPredicatesChange={() => {}}
                  onResetFilters={() => {}}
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
          columns={columns}
          rows={rows}
          getRowId={(row) => row.id}
          sort={sort}
          onSortChange={setSort}
          density={density}
          rowHref={rowHref}
          linkComponent={Link}
          selection={{
            selectedIds,
            onSelectionChange: setSelectedIds,
            selectAllLabel: t('common.selectAllLabel'),
            selectRowLabel: (row) => t('common.selectRowLabel', { label: [row.number, row.contactLabel].filter(Boolean).join(' · ') }),
          }}
          loading={isLoading}
          refetching={isRefetching && !isLoading}
          fetchingNextPage={isFetchingNextPage}
          hasNextPage={Boolean(hasNextPage)}
          onLoadMore={() => fetchNextPage()}
          error={isError ? t('salesList.loadError') : null}
          onRetry={() => refetch()}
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
              <Button variant="default" onClick={() => setQuery('')}>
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
