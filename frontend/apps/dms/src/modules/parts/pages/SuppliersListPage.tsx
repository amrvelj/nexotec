import { useEffect, useMemo, useState } from 'react'
import { Anchor, Stack, Text, Title } from '@mantine/core'
import { useQuery } from '@tanstack/react-query'
import { Building2 } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Link, useLocation, useNavigate, useNavigationType, useSearchParams } from 'react-router-dom'
import {
  ActionBar,
  ColumnConfigPanel,
  DataGrid,
  defaultColumnLayout,
  type FilterPredicate,
  type GridColumnDef,
  offeredPredicates,
  type SavedView,
  sortRowsInBrowser,
  type SortSpec,
  ViewsAndFilters,
} from '@nexotec/ui-kit'
import { fetchEveryPage } from '../../../api/fetchEveryPage'
import type { PartsSupplierRead } from '../../../api/types'
import { useAuth } from '../../../auth/AuthContext'
import { useCanWrite } from '../../../auth/useCanWrite'
import { useActionBarLabels } from '../../../hooks/useActionBarLabels'
import { useColumnPanelLabels } from '../../../hooks/useColumnPanelLabels'
import { useDataGridLabels } from '../../../hooks/useDataGridLabels'
import { useGridPreferences } from '../../../hooks/useGridPreferences'
import { useSavedViews } from '../../../hooks/useSavedViews'
import { useSortInUrl } from '../../../hooks/useSortInUrl'
import { useUiPreferencesContext } from '../../../hooks/UiPreferencesContext'
import { useViewsAndFiltersLabels } from '../../../hooks/useViewsAndFiltersLabels'
import { toSwissLocale, type SupportedLanguage } from '../../../i18n'
import { apiRefusalText } from '../../../utils/apiRefusal'
import { columnRegistryOf } from '../../../utils/columnRegistry'
import { buildSupplierRowMenu } from '../components/supplierRowMenu'
import { buildSupplierFilterFields, contactHref, filterSuppliers, parseFiltersParam, supplierHref } from '../partsOptions'
import { isRefused } from '../../../shared/refusal'

const GRID_KEY = 'parts.suppliers'
const DEFAULT_SORT: SortSpec[] = [{ field: 'name', direction: 'asc' }]

/**
 * T14 — the suppliers (KAN-963; slice 2, section 3.2, ruling 199): the group's company contacts
 * holding the role «supplier» and what Parts keeps about each. A Betrieb's suppliers are a short
 * list: read whole and sorted in the browser (ADR-158), the sort in the URL (ADR-056), every field
 * a column (ADR-060), our customer number and «order by» shown by default, the row menu T15's
 * (ADR-061). A contact that lost the role leaves the list (T15 still reads it). Every column is
 * filterable (KAN-1070): filters and saved views in the one control (ADR-058), the filters in the URL,
 * applied in the browser where the list is sorted (ADR-338). The open purchase
 * orders and returns the design shows come with them (KAN-966, KAN-967).
 */
export function SuppliersListPage() {
  const { t, i18n } = useTranslation()
  const locale = toSwissLocale(i18n.language as SupportedLanguage)
  const navigate = useNavigate()
  const { activeDealership } = useAuth()
  const dealershipId = activeDealership?.id ?? ''
  const canWrite = useCanWrite('parts_articles')
  const labels = useDataGridLabels()
  const actionBarLabels = useActionBarLabels()
  const columnPanelLabels = useColumnPanelLabels()
  const viewsAndFiltersLabels = useViewsAndFiltersLabels()
  const savedViews = useSavedViews(GRID_KEY)
  const [appliedViewId, setAppliedViewId] = useState<string | null>(null)
  const { density, setDensity } = useUiPreferencesContext()
  // The search lives in the URL (ADR-056); a short list is searched where it is sorted, in the
  // browser. The box keeps its own copy: react-router commits a navigation as a transition, and a
  // text field fed from one loses the keys typed before it commits. Our own writes replace the entry
  // and are not fed back; back, forward or a link (any other navigation) sets the box from the URL.
  const [searchParams, setSearchParams] = useSearchParams()
  const urlQuery = searchParams.get('q') ?? ''
  const [query, setQuery] = useState(urlQuery)
  const locationKey = useLocation().key
  const navigationType = useNavigationType()
  useEffect(() => {
    if (navigationType !== 'REPLACE') setQuery(urlQuery)
  }, [locationKey, navigationType, urlQuery])
  const search = (next: string) => {
    setQuery(next)
    setSearchParams(
      (prev) => {
        const params = new URLSearchParams(prev)
        if (next) params.set('q', next)
        else params.delete('q')
        return params
      },
      { replace: true },
    )
  }
  const gridPrefs = useGridPreferences(GRID_KEY, { sort: DEFAULT_SORT })
  const [sort, setSort] = useSortInUrl(gridPrefs, 'sort')
  const filterFields = useMemo(() => buildSupplierFilterFields(t), [t])
  // A predicate from the URL or a saved view that this grid does not apply is neither applied nor shown (ADR-102).
  const filtersParam = searchParams.get('filters')
  const predicates = useMemo(() => offeredPredicates(parseFiltersParam(filtersParam), filterFields), [filtersParam, filterFields])
  const setPredicates = (next: FilterPredicate[]) =>
    setSearchParams(
      (prev) => {
        const params = new URLSearchParams(prev)
        if (next.length > 0) params.set('filters', JSON.stringify(next))
        else params.delete('filters')
        return params
      },
      { replace: true },
    )
  const applyView = (view: SavedView) => {
    setAppliedViewId(view.id)
    if (view.snapshot.sort) setSort(view.snapshot.sort)
    if (view.snapshot.columnLayout) gridPrefs.setColumnLayout(view.snapshot.columnLayout)
    setPredicates(view.snapshot.filters ?? [])
  }
  const currentViewName = (appliedViewId && savedViews.views.find((v) => v.id === appliedViewId)?.name) || t('parts.suppliers.allView')

  const suppliers = useQuery({
    queryKey: ['parts-suppliers', dealershipId, 'list'],
    queryFn: () => fetchEveryPage<PartsSupplierRead>(`/dealerships/${dealershipId}/parts/suppliers`),
    enabled: dealershipId !== '',
  })

  const columns: GridColumnDef<PartsSupplierRead>[] = useMemo(() => {
    const text = (value: string | null) => value ?? ''
    const days = (value: number | null) => (value === null ? '' : t('parts.supplier.days', { count: value }))
    return [
      {
        id: 'name',
        header: t('parts.suppliers.columns.name'),
        cell: ({ row }) => (
          <Text fz="sm" fw={600} truncate>
            {row.original.name}
          </Text>
        ),
        meta: { pinned: 'left', locked: true, width: 260, sortField: 'name', sortValue: (row) => row.name },
      },
      {
        id: 'accountNumber',
        header: t('parts.supplier.accountNumber'),
        cell: ({ row }) => text(row.original.accountNumber),
        meta: { mono: true, sortField: 'accountNumber', sortValue: (row) => row.accountNumber ?? '' },
      },
      {
        id: 'orderCutoff',
        header: t('parts.supplier.orderCutoff'),
        cell: ({ row }) => text(row.original.orderCutoff),
        meta: { width: 320, sortField: 'orderCutoff', sortValue: (row) => row.orderCutoff ?? '' },
      },
      {
        id: 'deliveryTimes',
        header: t('parts.supplier.deliveryTimes'),
        cell: ({ row }) => text(row.original.deliveryTimes),
        meta: { defaultVisible: false, width: 260, sortField: 'deliveryTimes', sortValue: (row) => row.deliveryTimes ?? '' },
      },
      {
        id: 'shopUrl',
        header: t('parts.supplier.shopUrl'),
        cell: ({ row }) =>
          row.original.shopUrl ? (
            // A link inside a cell sits above the row's own link (the kit's grid: `position: relative`).
            <Anchor href={row.original.shopUrl} target="_blank" rel="noopener noreferrer" fz="sm" style={{ position: 'relative' }}>
              {row.original.shopUrl}
            </Anchor>
          ) : (
            ''
          ),
        meta: { defaultVisible: false, width: 260, sortField: 'shopUrl', sortValue: (row) => row.shopUrl ?? '' },
      },
      {
        id: 'orderEmail',
        header: t('parts.supplier.orderEmail'),
        cell: ({ row }) => text(row.original.orderEmail),
        meta: { defaultVisible: false, width: 240, sortField: 'orderEmail', sortValue: (row) => row.orderEmail ?? '' },
      },
      {
        id: 'returnDays',
        header: t('parts.supplier.returnDays'),
        cell: ({ row }) => days(row.original.returnDays),
        meta: { defaultVisible: false, align: 'right', sortField: 'returnDays', sortValue: (row) => row.returnDays ?? -1 },
      },
      {
        id: 'oldPartsReturnDays',
        header: t('parts.supplier.oldPartsReturnDays'),
        cell: ({ row }) => days(row.original.oldPartsReturnDays),
        meta: { defaultVisible: false, align: 'right', sortField: 'oldPartsReturnDays', sortValue: (row) => row.oldPartsReturnDays ?? -1 },
      },
    ]
  }, [t])
  const columnRegistry = useMemo(() => columnRegistryOf(columns), [columns])
  const columnLayout = useMemo(() => gridPrefs.columnLayout ?? defaultColumnLayout(columnRegistry), [gridPrefs.columnLayout, columnRegistry])
  const rows = useMemo(() => {
    const needle = query.trim().toLocaleLowerCase(locale)
    const found = (suppliers.data?.items ?? []).filter(
      (row) =>
        !needle ||
        [row.name, row.accountNumber, row.orderCutoff, row.deliveryTimes, row.orderEmail, row.shopUrl].some((value) =>
          (value ?? '').toLocaleLowerCase(locale).includes(needle),
        ),
    )
    return sortRowsInBrowser(filterSuppliers(found, predicates, filterFields, locale), sort, columns, locale)
  }, [suppliers.data, query, sort, columns, locale, predicates, filterFields])

  return (
    <Stack gap="md">
      <div>
        <Title order={2}>{t('parts.suppliers.title')}</Title>
        <Text c="dimmed" fz="sm">
          {t('parts.suppliers.subtitle')}
        </Text>
      </div>
      <ActionBar
        labels={actionBarLabels}
        searchValue={query}
        onSearchChange={search}
        searchPlaceholder={t('parts.suppliers.searchPlaceholder')}
        density={density}
        onDensityChange={setDensity}
        onRefresh={() => void suppliers.refetch()}
        refreshing={suppliers.isRefetching}
        filterSlot={
          <ViewsAndFilters
            labels={viewsAndFiltersLabels}
            currentViewName={currentViewName}
            views={savedViews.views}
            onApplyView={applyView}
            onSaveCurrentAsView={(name) => savedViews.saveView(name, { sort, columnLayout: gridPrefs.columnLayout ?? undefined, filters: predicates })}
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
      <DataGrid<PartsSupplierRead>
        ariaLabel={t('parts.suppliers.title')}
        columns={columns}
        rows={rows}
        getRowId={(row) => row.contactId}
        sort={sort}
        onSortChange={setSort}
        density={density}
        rowHref={(row) => supplierHref(row.contactId)}
        linkComponent={Link}
        rowActions={(row) =>
          buildSupplierRowMenu(t, row, {
            onOpen: () => navigate(supplierHref(row.contactId)),
            onEdit: canWrite ? () => navigate(`${supplierHref(row.contactId)}?dialog=edit`) : undefined,
            onOpenContact: () => navigate(contactHref(row.contactId)),
          })
        }
        loading={suppliers.isLoading}
        // A refusal (403) is said as the app's refusal, not as a failure, and offers no retry
        // that would be refused again (KAN-1078).
        error={suppliers.isError ? apiRefusalText(t, suppliers.error, 'parts.suppliers.loadError') : null}
        onRetry={isRefused(suppliers.error) ? undefined : () => void suppliers.refetch()}
        fetchingNextPage={false}
        hasNextPage={false}
        onLoadMore={() => {}}
        total={rows.length}
        totalIsEstimate={false}
        isFiltered={query.trim() !== '' || predicates.length > 0}
        labels={labels}
        emptyState={{ icon: <Building2 size={24} />, title: t('parts.suppliers.none'), description: t('parts.suppliers.noneHint') }}
        columnLayout={columnLayout}
        onColumnLayoutChange={gridPrefs.setColumnLayout}
      />
      <Text c="dimmed" fz="xs">
        {t('parts.suppliers.note')}
      </Text>
    </Stack>
  )
}
