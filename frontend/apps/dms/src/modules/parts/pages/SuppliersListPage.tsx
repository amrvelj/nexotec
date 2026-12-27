import { useEffect, useMemo, useState } from 'react'
import { Anchor, Stack, Text } from '@mantine/core'
import { useQuery } from '@tanstack/react-query'
import { Building2 } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Link, useLocation, useNavigate, useNavigationType } from 'react-router-dom'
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
import { fetchEveryPage } from '../../../api/fetchEveryPage'
import type { PartsSupplierRead } from '../../../api/types'
import { useAuth } from '../../../auth/AuthContext'
import { useCanWrite } from '../../../auth/useCanWrite'
import { useDataGridLabels } from '../../../shared/grid/useDataGridLabels'
import { useRowMenuLinkLabels } from '../../../shared/grid/useRowMenuLinkLabels'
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
import { buildSupplierRowMenu } from '../components/supplierRowMenu'
import { buildSupplierFilterFields, contactHref, filterSuppliers, supplierHref } from '../partsOptions'
import { isRefused } from '../../../shared/refusal'
import { parseFiltersParam } from '../../../shared/grid/filtersParam'

const GRID_KEY = 'parts.suppliers'
const DEFAULT_SORT: SortSpec[] = [{ field: 'name', direction: 'asc' }]

/**
 * T14 — the suppliers (KAN-963; slice 2, section 3.2, ruling 199): the group's company contacts
 * holding the role «supplier» and what Parts keeps about each. A Betrieb's suppliers are a short
 * list: read whole and sorted in the browser (ADR-158), the sort in the URL (ADR-056), every field
 * a column (ADR-060), our customer number and «order by» shown by default, the row menu T15's
 * (ADR-061). A contact that lost the role leaves the list (T15 still reads it). Every column is
 * filterable (KAN-1070): on the toolbar line (ADR-377 (1), KAN-1207) — «Filter» and each heading's editor, own views as tabs —, the filters in the URL,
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
  const rowMenuLinkLabels = useRowMenuLinkLabels()
  const conditionLabels = useFilterConditionLabels()
  const toolbarLabels = useGridToolbarLabels()
  const editorLabels = useFilterEditorLabels()
  const filterPanelLabels = useGridFilterPanelLabels()
  const headingFilterLabels = useHeadingFilterLabels()
  const sortedBy = useGridSortedByLabel()
  const savedViews = useSavedViews(GRID_KEY)
  const [appliedViewId, setAppliedViewId] = useState<string | null>(null)
  const { density, setDensity } = useUiPreferencesContext()
  // The search lives in the URL (ADR-056); a short list is searched where it is sorted, in the
  // browser. The box keeps its own copy: react-router commits a navigation as a transition, and a
  // text field fed from one loses the keys typed before it commits. Our own writes replace the entry
  // and are not fed back; back, forward or a link (any other navigation) sets the box from the URL.
  // KAN-1107: every URL write patches the params; several in one handler compose.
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
  const filterFields = useMemo(() => buildSupplierFilterFields(t), [t])
  // A predicate from the URL or a saved view that this grid does not apply is neither applied nor shown (ADR-102).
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

  // KAN-1207 (UIR-04; ADR-377 (1)): the toolbar line. A short list has one standard view, «Alle», with
  // the suppliers it holds; the user's own views follow (KAN-1284). ADR-102: an own view whose filters the
  // grid narrowed is no tab's.
  const appliedView = savedViews.views.find((v) => v.id === appliedViewId)
  const ownViewId =
    appliedView && offeredPredicates(appliedView.snapshot.filters ?? [], filterFields).length === (appliedView.snapshot.filters ?? []).length
      ? appliedView.id
      : null
  const toolbarViews: GridToolbarView[] = [
    { id: 'all', label: t('parts.suppliers.views.all'), count: suppliers.data ? suppliers.data.items.length : null },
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
      search={{ value: query, onChange: search, placeholder: t('parts.suppliers.searchPlaceholder') }}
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
      onRefresh={() => void suppliers.refetch()}
      refreshing={suppliers.isRefetching}
      labels={toolbarLabels}
    />
  )

  return (
    <Stack gap="md">
      <div>
        <PageTitle>{t('parts.suppliers.title')}</PageTitle>
        <Text c="dimmed" fz="sm">
          {t('parts.suppliers.subtitle')}
        </Text>
      </div>
      <DataGrid<PartsSupplierRead>
        ariaLabel={t('parts.suppliers.title')}
        columns={columns}
        rows={rows}
        getRowId={(row) => row.contactId}
        sort={sort}
        onSortChange={setSort}
        density={density}
        toolbar={toolbar}
        rowHref={(row) => supplierHref(row.contactId)}
        rowMenuLinkLabels={rowMenuLinkLabels}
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
        headingFilters={{
          columnIds: new Set(filterFields.map((f) => f.id)),
          filteredIds: new Set(predicates.map((p) => p.fieldId)),
          renderEditor: (columnId, onClose) => renderEditor(columnId, { onClose }),
          labels: headingFilterLabels,
        }}
        labels={{ ...labels, sortedBy }}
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
