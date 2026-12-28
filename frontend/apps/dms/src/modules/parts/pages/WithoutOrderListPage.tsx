import { useEffect, useMemo, useState } from 'react'
import { Alert, Stack, Text } from '@mantine/core'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { PackageX } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { useLocation, useNavigationType } from 'react-router-dom'
import {
  PageTitle,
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
  sortRowsInBrowser,
  type SortSpec,
  toggleColumnVisibility,
} from '@nexotec/ui-kit'
import { api } from '../../../api/client'
import type { PartsWithoutOrderList, PartWithoutOrderRead } from '../../../api/types'
import { useAuth } from '../../../auth/AuthContext'
import { useCanWrite } from '../../../auth/useCanWrite'
import { useReadsWithPrices } from '../../../auth/useReadsWithPrices'
import { closeOnly } from '../../../shared/closeOnly'
import { useDataGridLabels } from '../../../shared/grid/useDataGridLabels'
import { useGridPreferences } from '../../../shared/grid/useGridPreferences'
import { useSavedViews } from '../../../shared/grid/useSavedViews'
import { useSortInUrl } from '../../../shared/grid/useSortInUrl'
import { useSearchParamsPatch } from '../../../shared/useSearchParamsPatch'
import { useUiPreferencesContext } from '../../../shared/UiPreferencesContext'
import { useFilterConditionLabels } from '../../../shared/grid/useFilterConditionLabels'
import { useGridToolbarLabels } from '../../../shared/grid/useGridToolbarLabels'
import { useFilterEditorLabels } from '../../../shared/grid/useFilterEditorLabels'
import { useGridFilterPanelLabels, useGridSortedByLabel, useHeadingFilterLabels } from '../../../shared/grid/useGridFilterLabels'
import { toSwissLocale, type SupportedLanguage } from '../../../i18n'
import { apiRefusalText } from '../../../shared/apiRefusal'
import { columnRegistryOf } from '../../../shared/grid/columnRegistry'
import { formatCurrencyChf, formatDateTime } from '../../../shared/format'
import { isRefused } from '../../../shared/refusal'
import { buildWithoutOrderRowMenu } from '../components/withoutOrderRowMenu'
import { WriteOffDialog } from '../components/WriteOffDialog'
import { buildWithoutOrderFilterFields, filterPartsWithoutOrder, formatUnitPrice, plainQuantity } from '../partsOptions'
import { parseFiltersParam } from '../../../shared/grid/filtersParam'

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
  const withCost = useReadsWithPrices('workshop')
  const labels = useDataGridLabels()
  const conditionLabels = useFilterConditionLabels()
  const toolbarLabels = useGridToolbarLabels()
  const editorLabels = useFilterEditorLabels()
  const filterPanelLabels = useGridFilterPanelLabels()
  const headingFilterLabels = useHeadingFilterLabels()
  const sortedBy = useGridSortedByLabel()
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
  /** A field's one filter (ADR-102) replaced, or dropped with `null`: the view is now the user's own. */
  const setFieldFilter = (fieldId: string, next: FilterPredicate | null) => {
    setPredicates([...predicates.filter((p) => p.fieldId !== fieldId), ...(next ? [next] : [])])
    setAppliedViewId(null)
  }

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
    const all: GridColumnDef<PartWithoutOrderRead>[] = [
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
    // KAN-872: a user reading Werkstatt «ohne Preise» gets no cost; the two cost columns go with it.
    return withCost ? all : all.filter((column) => column.id !== 'unitValue' && column.id !== 'value')
  }, [t, locale, withCost])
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

  // KAN-1207 (UIR-04; ADR-377 (1)): the toolbar line. A short list has one standard view, «Alle», with
  // the parts it holds; the user's own views follow (KAN-1284). ADR-102: an own view whose filters the
  // grid narrowed is no tab's.
  const appliedView = savedViews.views.find((v) => v.id === appliedViewId)
  const ownViewId =
    appliedView && offeredPredicates(appliedView.snapshot.filters ?? [], filterFields).length === (appliedView.snapshot.filters ?? []).length
      ? appliedView.id
      : null
  const toolbarViews: GridToolbarView[] = [
    { id: 'all', label: t('parts.withoutOrder.views.all'), count: list.data ? list.data.items.length : null },
    ...savedViews.views.map((own) => ({ id: own.id, label: own.name, own: true, isDefault: own.isDefault })),
  ]
  const selectView = (id: string) => {
    if (id === 'all') {
      setAppliedViewId(null)
      setPredicates([])
      return
    }
    const own = savedViews.views.find((v) => v.id === id)
    if (own) applyView(own)
  }
  const sortable = (fieldId: string) => columns.some((c) => c.id === fieldId && c.meta?.sortField)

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
          shown && sortable(fieldId)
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
      activeViewId={appliedViewId ? ownViewId : predicates.length === 0 ? 'all' : null}
      onSelectView={selectView}
      ownViews={{
        onSave: (name) => setAppliedViewId(savedViews.saveView(name, { sort, columnLayout: gridPrefs.columnLayout ?? undefined, filters: predicates })),
        onSetDefault: savedViews.setDefaultView,
        onDelete: (id) => {
          savedViews.deleteView(id)
          if (appliedViewId === id) setAppliedViewId(null)
        },
      }}
      search={{ value: query, onChange: search, placeholder: t('parts.withoutOrder.searchPlaceholder') }}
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
      onRefresh={() => void list.refetch()}
      refreshing={list.isRefetching}
      labels={toolbarLabels}
    />
  )

  return (
    <Stack gap="md">
      <div>
        <PageTitle>{t('parts.withoutOrder.title')}</PageTitle>
        <Text c="dimmed" fz="sm">
          {t('parts.withoutOrder.subtitle')}
        </Text>
      </div>
      {writtenOff && (
        <Alert color="green" withCloseButton closeButtonLabel={t('common.dismiss')} onClose={() => setWrittenOff(null)}>
          {t('parts.withoutOrder.writeOff.done', { number: writtenOff })}
        </Alert>
      )}
      <DataGrid<PartWithoutOrderRead>
        ariaLabel={t('parts.withoutOrder.title')}
        columns={columns}
        rows={rows}
        getRowId={(row) => row.id}
        sort={sort}
        onSortChange={setSort}
        density={density}
        toolbar={toolbar}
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
        headingFilters={{
          columnIds: new Set(filterFields.map((f) => f.id)),
          filteredIds: new Set(predicates.map((p) => p.fieldId)),
          renderEditor: (columnId, onClose) => renderEditor(columnId, { onClose }),
          labels: headingFilterLabels,
        }}
        labels={{ ...labels, sortedBy }}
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
        onClose={() => setWritingOff(closeOnly(writingOff))}
        onDone={(done) => {
          setWritingOff(closeOnly(writingOff))
          setWrittenOff(done.documentNumber)
          void queryClient.invalidateQueries({ queryKey })
        }}
      />
    </Stack>
  )
}
