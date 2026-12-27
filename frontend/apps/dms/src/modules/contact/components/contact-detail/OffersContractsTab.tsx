import { useCallback, useMemo, type ReactNode } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { Alert, Button, Group, Stack } from '@mantine/core'
import { Handshake } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import {
  DataGrid,
  SalesStatusBadge,
  SalesTypeBadge,
  sortRowsInBrowser,
  type GridColumnDef,
  type SalesDealStatus,
  type SortSpec,
  GridFilterPanel,
  offeredPredicates,
  type EmptyStateConfig,
  type FilterPredicate,
  type HeadingFilters,
} from '@nexotec/ui-kit'
import { useUiPreferencesContext } from '../../../../shared/UiPreferencesContext'
import { formatDate, formatCurrencyChf } from '../../../../shared/format'
import {
  buildDealRowActions,
  translatedSalesDealStatusLabel,
  translatedSalesEntityTypeLabel,
  useCancelOffer,
  useContractLifecycle,
  useCreateContractRowMenu,
  useOfferLifecycle,
  useTakeOverDeal,
  type DealRowMenuTarget,
} from '../../../sales'
import { useCanWrite } from '../../../../auth/useCanWrite'
import { MARGIN_FIGURE_MODULES, useReadsWithPrices } from '../../../../auth/useReadsWithPrices'
import type { SalesContractRead, SalesOfferRead } from '../../../../api/types'
import { useDataGridLabels } from '../../../../shared/grid/useDataGridLabels'
import { useRowMenuLinkLabels } from '../../../../shared/grid/useRowMenuLinkLabels'
import { useGridSortedByLabel } from '../../../../shared/grid/useGridFilterLabels'
import { tabEmptyFiltered } from './tabEmptyFiltered'
import { buildContactDealFilterFields, filterContactDeals } from '../../contactOptions'
import { useBrowserTabGrid } from './useBrowserTabGrid'

/**
 * KAN-45 / FR-06 tab 3 — "the Sales overview grid embedded and filtered by
 * contactId". Columns and the offer/contract row link mirror `SalesListPage`
 * so this reads as the same grid, not a second table.
 *
 * Scope: the acting dealership's offers and contracts for this contact, not
 * the group's (`/v1/sales/*` scope on `principal.tenant_id`; Contact is
 * group-scoped, ADR-014). The group-wide view is the Phase C reporting
 * projection keyed by `group_id`.
 *
 * An offer that has since become a contract is shown once, as the contract —
 * the same one-row-per-deal-lineage rule the Sales overview's `sales_deal`
 * projection applies.
 *
 * KAN-953: every row carries the Sales list's row menu (ADR-061), and the
 * hosts read every page of both lists, so no deal is cut off.
 */
export interface ContactDealRow extends DealRowMenuTarget {
  id: string
  entityType: 'offer' | 'contract'
  /** Null for an offer cancelled before it was generated (KAN-1695). */
  number: string | null
  status: SalesDealStatus
  contactLabel: string | null
  vehicleLabel: string | null
  grossPrice: string | null
  margin: string | null
  updatedAt: string
  href: string
}

function offerRow(o: SalesOfferRead): ContactDealRow {
  return {
    id: o.id,
    entityType: 'offer',
    number: o.offerNumber,
    status: o.status as SalesDealStatus,
    contactLabel: o.contactLabel,
    vehicleLabel: o.vehicleLabel,
    grossPrice: o.grossPrice,
    margin: o.margin,
    updatedAt: o.updatedAt,
    href: `/sales/offers/${o.id}`,
    offerId: o.id,
    contractId: null,
    ownerUserId: o.ownerUserId ?? null,
    ownerLabel: o.ownerLabel ?? null,
    liveContractNumber: o.liveContractNumber ?? null,
  }
}

function contractRow(c: SalesContractRead): ContactDealRow {
  return {
    id: c.id,
    entityType: 'contract',
    number: c.contractNumber,
    status: c.status as SalesDealStatus,
    contactLabel: c.contactLabel,
    vehicleLabel: c.vehicleLabel,
    grossPrice: c.grossPrice,
    margin: c.margin,
    updatedAt: c.updatedAt,
    href: `/sales/contracts/${c.id}`,
    offerId: c.offerId ?? null,
    contractId: c.id,
    contractSignedAt: c.signedAt ?? null,
    ownerUserId: c.ownerUserId ?? null,
    ownerLabel: c.ownerLabel ?? null,
  }
}

/** Offers + contracts as one deal list, newest first, an offer that became a
 * contract folded into its contract row. Exported for the count on the tab. */
export function toContactDealRows(
  offers: SalesOfferRead[],
  contracts: SalesContractRead[],
): ContactDealRow[] {
  const supersededOfferIds = new Set(contracts.map((c) => c.offerId).filter((id): id is string => id != null))
  const rows = [
    ...offers.filter((o) => !supersededOfferIds.has(o.id)).map(offerRow),
    ...contracts.map(contractRow),
  ]
  return rows.sort((a, b) => (a.updatedAt < b.updatedAt ? 1 : a.updatedAt > b.updatedAt ? -1 : 0))
}

/** The deal grid's columns, each sorting in the browser by what its cell shows (KAN-1106). KAN-872:
 * the margin has none for a user from whom the server withholds it. */
function useDealColumns(locale: string): GridColumnDef<ContactDealRow>[] {
  const { t } = useTranslation()
  const marginShown = useReadsWithPrices(...MARGIN_FIGURE_MODULES)
  return useMemo(() => {
    const columns: GridColumnDef<ContactDealRow>[] = [
      {
        id: 'number',
        header: t('salesList.columns.number'),
        cell: ({ row }) => row.original.number ?? t('salesEnums.withoutNumber'),
        meta: { mono: true, sortField: 'number', sortValue: (row) => row.number },
      },
      {
        id: 'entityType',
        header: t('salesList.columns.type'),
        cell: ({ row }) => <SalesTypeBadge entityType={row.original.entityType} label={translatedSalesEntityTypeLabel(t, row.original.entityType)} />,
        meta: { sortField: 'entityType', sortValue: (row) => translatedSalesEntityTypeLabel(t, row.entityType) },
      },
      {
        id: 'contactLabel',
        header: t('salesList.columns.contact'),
        cell: ({ row }) => row.original.contactLabel ?? '—',
        meta: { sortField: 'contactLabel', sortValue: (row) => row.contactLabel },
      },
      {
        id: 'vehicleLabel',
        header: t('salesList.columns.vehicle'),
        cell: ({ row }) => row.original.vehicleLabel ?? '—',
        meta: { sortField: 'vehicleLabel', sortValue: (row) => row.vehicleLabel },
      },
      {
        id: 'grossPrice',
        header: t('salesList.columns.grossPrice'),
        cell: ({ row }) =>
          row.original.grossPrice != null ? formatCurrencyChf(Number(row.original.grossPrice)) : '—',
        meta: { align: 'right', sortField: 'grossPrice', sortValue: (row) => (row.grossPrice == null ? null : Number(row.grossPrice)) },
      },
      {
        id: 'status',
        header: t('salesList.columns.status'),
        cell: ({ row }) => (
          <SalesStatusBadge
            status={row.original.status}
            label={translatedSalesDealStatusLabel(t, row.original.status)}
          />
        ),
        meta: { sortField: 'status', sortValue: (row) => translatedSalesDealStatusLabel(t, row.status) },
      },
      {
        id: 'margin',
        header: t('salesList.columns.margin'),
        cell: ({ row }) => (row.original.margin != null ? formatCurrencyChf(Number(row.original.margin)) : '—'),
        meta: { align: 'right', sortField: 'margin', sortValue: (row) => (row.margin == null ? null : Number(row.margin)) },
      },
      {
        id: 'updatedAt',
        header: t('salesList.columns.changed'),
        cell: ({ row }) => formatDate(row.original.updatedAt, locale),
        meta: { align: 'right', sortField: 'updatedAt', sortValue: (row) => row.updatedAt },
      },
    ]
    return marginShown ? columns : columns.filter((column) => column.id !== 'margin')
  }, [t, locale, marginShown])
}

export interface OffersContractsTabProps {
  offers: SalesOfferRead[]
  contracts: SalesContractRead[]
  loading: boolean
  error: string | null
  locale: string
  /** Absent for a role that may not write offers (KAN-884, ADR-104): the button is hidden. */
  onNewOffer?: () => void
  newOfferDisabled?: boolean
  newOfferDisabledReason?: string
  // KAN-58 — the empty-state's own "New contract" entry point, mirroring
  // "New offer" above (previously this tab's empty state had no contract
  // path at all — flagged during KAN-58's plan and folded into its scope).
  /** Absent for a role that may not write contracts (KAN-884): the button is hidden. */
  onNewContract?: () => void
  newContractDisabled?: boolean
  newContractDisabledReason?: string
  /** KAN-927 — the Stock detail renders this same grid for one car and says
   * its own empty state; Contact 360 keeps the contact's wording. */
  emptyStateText?: { title: string; description: string }
  /** KAN-953 — a row action changed a deal («Übernehmen»): the host reads its lists again. */
  onDealsChanged?: () => void
  /** KAN-1106 — Contact 360's tab: every column sorts and filters («Geändert» «ab» / «bis» a
   * day, ADR-389) in the browser (ADR-338, ADR-158), filters and sort in the URL as `dealsFilters` and `dealsSort`, saved
   * views on the toolbar line (ADR-058; KAN-1207). Off, the grid is as it was: Stock's detail (KAN-927). */
  viewsAndFilters?: boolean
  /** The toolbar's refresh is `onDealsChanged`; while the host reads again. */
  refreshing?: boolean
}

const NOT_SORTABLE: ReadonlySet<string> = new Set()

export function OffersContractsTab(props: OffersContractsTabProps) {
  const rows = useMemo(() => toContactDealRows(props.offers, props.contracts), [props.offers, props.contracts])
  if (props.viewsAndFilters) return <FilterableDealsGrid {...props} rows={rows} />
  return <DealsGrid {...props} rows={rows} sort={[]} onSortChange={() => {}} sortableFields={NOT_SORTABLE} isFiltered={false} />
}

/** The tab with its views and filters (KAN-1106); `filterContactDeals` is registered in
 * `architecture/grid-filters-are-applied.test.ts`. */
function FilterableDealsGrid({ rows, locale, ...props }: OffersContractsTabProps & { rows: ContactDealRow[] }) {
  const { t } = useTranslation()
  const marginShown = useReadsWithPrices(...MARGIN_FIGURE_MODULES)
  const filterFields = useMemo(
    () => buildContactDealFilterFields(t).filter((field) => marginShown || field.id !== 'margin'),
    [t, marginShown],
  )
  const grid = useBrowserTabGrid(
    { gridKey: 'contact.deals', filtersParam: 'dealsFilters', sortParam: 'dealsSort' },
    filterFields,
    useCallback((stored: FilterPredicate[]) => offeredPredicates(stored, filterFields), [filterFields]),
  )
  const { sort, predicates } = grid
  const columns = useDealColumns(locale)
  const sortableIds = useMemo(() => new Set(columns.map((c) => c.id as string)), [columns])
  const shown = useMemo(
    () => sortRowsInBrowser(filterContactDeals(rows, predicates, filterFields, locale), sort, columns, locale),
    [rows, predicates, filterFields, sort, columns, locale],
  )
  return (
    <DealsGrid
      {...props}
      locale={locale}
      rows={shown}
      sort={sort}
      onSortChange={grid.setSort}
      isFiltered={predicates.length > 0}
      toolbar={grid.toolbar({
        count: props.loading ? null : rows.length,
        onRefresh: () => props.onDealsChanged?.(),
        refreshing: props.refreshing,
        sortableIds,
        panel: (close, fieldId) => <GridFilterPanel fields={filterFields} onClose={close} initialFieldId={fieldId} {...grid.panelProps(sortableIds)} />,
      })}
      headingFilters={grid.headingFilters(sortableIds)}
      emptyFilteredState={tabEmptyFiltered(t, { icon: <Handshake size={24} />, onClear: grid.clearFilters })}
    />
  )
}

function DealsGrid({
  loading,
  error,
  locale,
  onNewOffer,
  newOfferDisabled,
  newOfferDisabledReason,
  onNewContract,
  newContractDisabled,
  newContractDisabledReason,
  emptyStateText,
  onDealsChanged,
  rows,
  sort,
  onSortChange,
  sortableFields,
  isFiltered,
  toolbar,
  headingFilters,
  emptyFilteredState,
}: Omit<OffersContractsTabProps, 'viewsAndFilters' | 'offers' | 'contracts' | 'refreshing'> & {
  rows: ContactDealRow[]
  sort: SortSpec[]
  onSortChange: (next: SortSpec[]) => void
  sortableFields?: ReadonlySet<string>
  isFiltered: boolean
  toolbar?: ReactNode
  headingFilters?: HeadingFilters
  emptyFilteredState?: EmptyStateConfig
}) {
  const { t } = useTranslation()
  const dataGridLabels = useDataGridLabels()
  const sortedBy = useGridSortedByLabel()
  const rowMenuLinkLabels = useRowMenuLinkLabels()
  const { density } = useUiPreferencesContext()

  // KAN-953 (ADR-061): the Sales list's row menu, its one definition.
  const navigate = useNavigate()
  const takeOver = useTakeOverDeal()
  const canCreateContract = useCanWrite('sales_contracts')
  const contractFromOffer = useCreateContractRowMenu()
  // KAN-928 PR-2 — «Wieder öffnen» / «Löschen» on a cancelled offer's row.
  const canWriteOffers = useCanWrite('sales_offers')
  const offerLifecycle = useOfferLifecycle({ onReopened: () => onDealsChanged?.(), onDeleted: () => onDealsChanged?.() })
  // KAN-944 — «Offerte stornieren» on a sent offer's row (a draft has none, KAN-1695).
  const offerCancel = useCancelOffer({ onCancelled: () => onDealsChanged?.() })
  // KAN-928 — «Wieder öffnen» on a cancelled contract's row.
  const contractLifecycle = useContractLifecycle({ onReopened: () => onDealsChanged?.() })
  const rowActions = (row: ContactDealRow) =>
    buildDealRowActions(t, row, {
      currentUserId: takeOver.currentUserId,
      onOpen: () => navigate(row.href),
      onTakeOver: () =>
        void takeOver
          .takeOver(row.entityType, row.entityType === 'contract' ? (row.contractId ?? row.id) : (row.offerId ?? row.id))
          .then(() => onDealsChanged?.()),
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

  const columns = useDealColumns(locale)

  return (
    <Stack gap="sm">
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
      <DataGrid<ContactDealRow>
        columns={columns}
        rows={rows}
        getRowId={(row) => row.id}
        rowHref={(row) => row.href}
        rowMenuLinkLabels={rowMenuLinkLabels}
        linkComponent={Link}
        sort={sort}
        onSortChange={onSortChange}
        sortableFields={sortableFields}
        density={density}
        loading={loading}
        fetchingNextPage={false}
        hasNextPage={false}
        onLoadMore={() => {}}
        error={error}
        total={rows.length}
        totalIsEstimate={false}
        isFiltered={isFiltered}
        labels={toolbar ? { ...dataGridLabels, sortedBy } : dataGridLabels}
        toolbar={toolbar}
        headingFilters={headingFilters}
        emptyFilteredState={emptyFilteredState}
        rowActions={rowActions}
        emptyState={{
          icon: <Handshake size={24} />,
          title: emptyStateText?.title ?? t('contactDetail.offersContracts.emptyState.title'),
          description: emptyStateText?.description ?? t('contactDetail.offersContracts.emptyState.description'),
          action:
            onNewOffer || onNewContract ? (
              <Group gap="xs">
                {onNewOffer && (
                  <Button
                    size="xs"
                    onClick={onNewOffer}
                    disabled={newOfferDisabled}
                    title={newOfferDisabled ? newOfferDisabledReason : undefined}
                  >
                    {t('salesList.newOffer')}
                  </Button>
                )}
                {onNewContract && (
                  <Button
                    size="xs"
                    variant="outline"
                    onClick={onNewContract}
                    disabled={newContractDisabled}
                    title={newContractDisabled ? newContractDisabledReason : undefined}
                  >
                    {t('contactRowMenu.newContract')}
                  </Button>
                )}
              </Group>
            ) : undefined,
        }}
      />
    </Stack>
  )
}
