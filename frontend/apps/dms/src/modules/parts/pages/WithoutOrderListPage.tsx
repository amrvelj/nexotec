import { useEffect, useMemo, useState } from 'react'
import { Alert, Stack, Text, Title } from '@mantine/core'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { PackageX } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { useLocation, useNavigationType } from 'react-router-dom'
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
import { api } from '../../../api/client'
import type { PartsWithoutOrderList, PartWithoutOrderRead } from '../../../api/types'
import { useAuth } from '../../../auth/AuthContext'
import { useCanWrite } from '../../../auth/useCanWrite'
import { useActionBarLabels } from '../../../hooks/useActionBarLabels'
import { useColumnPanelLabels } from '../../../hooks/useColumnPanelLabels'
import { useDataGridLabels } from '../../../hooks/useDataGridLabels'
import { useGridPreferences } from '../../../hooks/useGridPreferences'
import { useSavedViews } from '../../../hooks/useSavedViews'
import { useSortInUrl } from '../../../hooks/useSortInUrl'
import { useSearchParamsPatch } from '../../../shared/useSearchParamsPatch'
import { useUiPreferencesContext } from '../../../hooks/UiPreferencesContext'
import { useViewsAndFiltersLabels } from '../../../hooks/useViewsAndFiltersLabels'
import { toSwissLocale, type SupportedLanguage } from '../../../i18n'
import { apiRefusalText } from '../../../utils/apiRefusal'
import { columnRegistryOf } from '../../../utils/columnRegistry'
import { formatCurrencyChf, formatDateTime } from '../../../utils/format'
import { isRefused } from '../../../shared/refusal'
import { buildWithoutOrderRowMenu } from '../components/withoutOrderRowMenu'
import { WriteOffDialog } from '../components/WriteOffDialog'
import { buildWithoutOrderFilterFields, filterPartsWithoutOrder, formatUnitPrice, plainQuantity } from '../partsOptions'
import { parseFiltersParam } from '../../../shared/filtersParam'

const GRID_KEY = 'parts.withoutOrder'
const DEFAULT_SORT: SortSpec[] = [{ field: 'since', direction: 'asc' }]

/**
 * T11 — «Teile ohne Auftrag» (KAN-1006 PR-2; slice 2, section 3.6): every piece that no longer
 * belongs to an order — today what a pack brought beyond its lines (ruling 93) — with where it
 * came from, its cause, its value and how long it has been here. A Betrieb's list is short: read
 * whole, sorted and filtered in the browser (ADR-158, ADR-338), the sort and filters in the URL
 * (ADR-056), every field a column (ADR-060). The purchase price and the value are only sent to a
 * reader with «see purchase prices and cost» (check 153); a piece that came without a price says
 * «Kosten unbekannt» (check 134). The row menu offers «Abschreiben» to the manager and the role
 * Parts (ruling 193). «Für anderen Auftrag» is a call of the order (ADR-273): its dialog comes with
 * the order's parts tab (KAN-1006 PR-3), and until then the note under the list says so.
 */
export function WithoutOrderListPage() {
  const { t, i18n } = useTranslation()
  const locale = toSwissLocale(i18n.language as SupportedLanguage)
  const queryClient = useQueryClient()
  const { activeDealership } = useAuth()
  const dealershipId = activeDealership?.id ?? ''
  const canWriteOff = useCanWrite('parts')
  const labels = useDataGridLabels()
  const actionBarLabels = useActionBarLabels()
  const columnPanelLabels = useColumnPanelLabels()
  const viewsAndFiltersLabels = useViewsAndFiltersLabels()
  const savedViews = useSavedViews(GRID_KEY)
  const [appliedViewId, setAppliedViewId] = useState<string | null>(null)
  const { density, setDensity } = useUiPreferencesContext()
  const [writingOff, setWritingOff] = useState<PartWithoutOrderRead | null>(null)
  const [writtenOff, setWrittenOff] = useState<string | null>(null)
  // The search lives in the URL (ADR-056), as T14's does; the box keeps its own copy (KAN-1107).
  const [searchParams, patchUrl] = useSearchParamsPatch()
  const urlQuery = searchParams.get('q') ?? ''
  const [query, setQuery] = useState(urlQuery)
  const locationKey = useLocation().key
  const navigationType = useNavigationType()
  useEffect(() => {
    if (navigationType !== 'REPLACE') setQuery(urlQuery)
  }, [locationKey, navigationType, urlQuery])
  const search = (next: string) => {
    setQuery(next)
    patchUrl({ q: next || null })
  }
  const gridPrefs = useGridPreferences(GRID_KEY, { sort: DEFAULT_SORT })
  const [sort, setSort] = useSortInUrl(gridPrefs, 'sort')
  const filterFields = useMemo(() => buildWithoutOrderFilterFields(t), [t])
  const filtersParam = searchParams.get('filters')
  const predicates = useMemo(() => offeredPredicates(parseFiltersParam(filtersParam), filterFields), [filtersParam, filterFields])
  const setPredicates = (next: FilterPredicate[]) => patchUrl({ filters: next.length > 0 ? JSON.stringify(next) : null })
  const applyView = (view: SavedView) => {
    setAppliedViewId(view.id)
    if (view.snapshot.sort) setSort(view.snapshot.sort)
    if (view.snapshot.columnLayout) gridPrefs.setColumnLayout(view.snapshot.columnLayout)
    setPredicates(view.snapshot.filters ?? [])
  }
  const currentViewName = (appliedViewId && savedViews.views.find((v) => v.id === appliedViewId)?.name) || t('parts.withoutOrder.allView')

  const queryKey = ['parts-without-order', dealershipId]
  const list = useQuery({
    queryKey,
    queryFn: () => api.get<PartsWithoutOrderList>(`/dealerships/${dealershipId}/parts/without-order`),
    enabled: dealershipId !== '',
  })

  const columns: GridColumnDef<PartWithoutOrderRead>[] = useMemo(() => {
    const cost = (row: PartWithoutOrderRead, figure: 'unitValue' | 'value') => {
      if (!row.cost) return ''
      const amount = row.cost[figure]
      if (amount === null) return t('parts.withoutOrder.costUnknown')
      return figure === 'unitValue' ? formatUnitPrice(amount) : formatCurrencyChf(Number(amount))
    }
    return [
      {
        id: 'articleNumber',
        header: t('parts.withoutOrder.columns.article'),
        cell: ({ row }) => (
          <Text fz="sm" fw={600} ff="monospace" truncate>
            {row.original.articleNumber}
          </Text>
        ),
        meta: { pinned: 'left', locked: true, width: 160, sortField: 'articleNumber', sortValue: (row) => row.articleNumber },
      },
      {
        id: 'articleName',
        header: t('parts.withoutOrder.columns.articleName'),
        cell: ({ row }) => row.original.articleName,
        meta: { width: 260, sortField: 'articleName', sortValue: (row) => row.articleName },
      },
      {
        id: 'quantity',
        header: t('parts.withoutOrder.columns.quantity'),
        cell: ({ row }) => `${plainQuantity(row.original.quantity)} ${row.original.unit ?? ''}`.trim(),
        meta: { align: 'right', sortField: 'quantity', sortValue: (row) => Number(row.quantity) },
      },
      {
        id: 'cause',
        header: t('parts.withoutOrder.columns.cause'),
        cell: ({ row }) => t(`parts.withoutOrder.cause.${row.original.cause}`),
        meta: { width: 200, sortField: 'cause', sortValue: (row) => row.cause },
      },
      {
        id: 'purchaseOrderNumber',
        header: t('parts.withoutOrder.columns.purchaseOrder'),
        cell: ({ row }) => row.original.purchaseOrderNumber,
        meta: { mono: true, sortField: 'purchaseOrderNumber', sortValue: (row) => row.purchaseOrderNumber },
      },
      {
        id: 'supplierName',
        header: t('parts.withoutOrder.columns.supplier'),
        cell: ({ row }) => row.original.supplierName,
        meta: { width: 220, sortField: 'supplierName', sortValue: (row) => row.supplierName },
      },
      {
        id: 'cameWithOrderNumber',
        header: t('parts.withoutOrder.columns.cameWith'),
        cell: ({ row }) => row.original.cameWithOrderNumber ?? '',
        meta: { mono: true, defaultVisible: false, sortField: 'cameWithOrderNumber', sortValue: (row) => row.cameWithOrderNumber ?? '' },
      },
      {
        id: 'locationName',
        header: t('parts.withoutOrder.columns.location'),
        cell: ({ row }) => row.original.locationName,
        meta: { width: 200, sortField: 'locationName', sortValue: (row) => row.locationName },
      },
      {
        id: 'since',
        header: t('parts.withoutOrder.columns.since'),
        cell: ({ row }) => formatDateTime(row.original.since, locale),
        meta: { width: 170, sortField: 'since', sortValue: (row) => row.since },
      },
      {
        id: 'unitValue',
        header: t('parts.withoutOrder.columns.unitValue'),
        cell: ({ row }) => cost(row.original, 'unitValue'),
        meta: { align: 'right', defaultVisible: false, sortField: 'unitValue', sortValue: (row) => Number(row.cost?.unitValue ?? -1) },
      },
      {
        id: 'value',
        header: t('parts.withoutOrder.columns.value'),
        cell: ({ row }) => cost(row.original, 'value'),
        meta: { align: 'right', sortField: 'value', sortValue: (row) => Number(row.cost?.value ?? -1) },
      },
    ]
  }, [t, locale])
  const columnRegistry = useMemo(() => columnRegistryOf(columns), [columns])
  const columnLayout = useMemo(() => gridPrefs.columnLayout ?? defaultColumnLayout(columnRegistry), [gridPrefs.columnLayout, columnRegistry])
  const rows = useMemo(() => {
    const needle = query.trim().toLocaleLowerCase(locale)
    const found = (list.data?.items ?? []).filter(
      (row) =>
        !needle ||
        [row.articleNumber, row.articleName, row.purchaseOrderNumber, row.supplierName, row.cameWithOrderNumber, row.locationName].some((value) =>
          (value ?? '').toLocaleLowerCase(locale).includes(needle),
        ),
    )
    return sortRowsInBrowser(filterPartsWithoutOrder(found, predicates, filterFields, locale), sort, columns, locale)
  }, [list.data, query, sort, columns, locale, predicates, filterFields])

  return (
    <Stack gap="md">
      <div>
        <Title order={2}>{t('parts.withoutOrder.title')}</Title>
        <Text c="dimmed" fz="sm">
          {t('parts.withoutOrder.subtitle')}
        </Text>
      </div>
      {writtenOff && (
        <Alert color="green" withCloseButton closeButtonLabel={t('common.dismiss')} onClose={() => setWrittenOff(null)}>
          {t('parts.withoutOrder.writeOff.done', { number: writtenOff })}
        </Alert>
      )}
      <ActionBar
        labels={actionBarLabels}
        searchValue={query}
        onSearchChange={search}
        searchPlaceholder={t('parts.withoutOrder.searchPlaceholder')}
        density={density}
        onDensityChange={setDensity}
        onRefresh={() => void list.refetch()}
        refreshing={list.isRefetching}
        filterSlot={
          <ViewsAndFilters
            labels={viewsAndFiltersLabels}
            currentViewName={currentViewName}
            views={savedViews.views}
            onApplyView={applyView}
            onSaveCurrentAsView={(name) => setAppliedViewId(savedViews.saveView(name, { sort, columnLayout: gridPrefs.columnLayout ?? undefined, filters: predicates }))}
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
      <DataGrid<PartWithoutOrderRead>
        ariaLabel={t('parts.withoutOrder.title')}
        columns={columns}
        rows={rows}
        getRowId={(row) => row.id}
        sort={sort}
        onSortChange={setSort}
        density={density}
        rowActions={(row) => buildWithoutOrderRowMenu(t, { onWriteOff: canWriteOff ? () => setWritingOff(row) : undefined })}
        loading={list.isLoading}
        error={list.isError ? apiRefusalText(t, list.error, 'parts.withoutOrder.loadError') : null}
        onRetry={isRefused(list.error) ? undefined : () => void list.refetch()}
        fetchingNextPage={false}
        hasNextPage={false}
        onLoadMore={() => {}}
        total={rows.length}
        totalIsEstimate={false}
        isFiltered={query.trim() !== '' || predicates.length > 0}
        labels={labels}
        emptyState={{ icon: <PackageX size={24} />, title: t('parts.withoutOrder.none'), description: t('parts.withoutOrder.noneHint') }}
        columnLayout={columnLayout}
        onColumnLayoutChange={gridPrefs.setColumnLayout}
      />
      <Text c="dimmed" fz="xs">
        {t('parts.withoutOrder.note')}
      </Text>
      <WriteOffDialog
        row={writingOff}
        reasonsListed={list.data?.writeOffReasonsListed ?? false}
        onClose={() => setWritingOff(null)}
        onDone={(done) => {
          setWritingOff(null)
          setWrittenOff(done.documentNumber)
          void queryClient.invalidateQueries({ queryKey })
        }}
      />
    </Stack>
  )
}
