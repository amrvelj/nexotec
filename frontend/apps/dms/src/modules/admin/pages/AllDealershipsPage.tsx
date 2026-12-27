import { useMemo, useState } from 'react'
import { Alert, Button, Stack, Text } from '@mantine/core'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router-dom'
import { Settings, ShieldCheck, Store } from 'lucide-react'
import {
  Badge,
  DataGrid,
  defaultColumnLayout,
  FilterEditor,
  type FilterPredicate,
  GridFilterPanel,
  gridFilterChips,
  GridToolbar,
  type GridToolbarView,
  offeredPredicates,
  type SavedView,
  sortRowsInBrowser,
  toggleColumnVisibility,
  type BadgeTone,
  type GridColumnDef,
  type RowMenuGroups,
} from '@nexotec/ui-kit'
import { allDealerships } from '../../../api/allDealerships'
import { ApiError } from '../../../api/client'
import type { DealershipRead } from '../../../api/types'
import {
  buildDealershipFilterFields,
  DEALERSHIP_STATUSES,
  dealershipName,
  dealershipPlace,
  filterDealerships,
  searchDealerships,
} from '../components/dealerships/dealershipFilters'
import { useDataGridLabels } from '../../../shared/grid/useDataGridLabels'
import { useFilterConditionLabels } from '../../../shared/grid/useFilterConditionLabels'
import { useFilterEditorLabels } from '../../../shared/grid/useFilterEditorLabels'
import { useGridFilterPanelLabels, useGridSortedByLabel, useHeadingFilterLabels } from '../../../shared/grid/useGridFilterLabels'
import { useGridPreferences } from '../../../shared/grid/useGridPreferences'
import { useGridToolbarLabels } from '../../../shared/grid/useGridToolbarLabels'
import { useSavedViews } from '../../../shared/grid/useSavedViews'
import { useSortInUrl } from '../../../shared/grid/useSortInUrl'
import { useUiPreferencesContext } from '../../../shared/UiPreferencesContext'
import { toSwissLocale, type SupportedLanguage } from '../../../i18n'
import { ADMINISTRATION_MENUS } from '../../../shared/administrationMenus'
import { useCommissioning } from '../../../shared/commissioning/useCommissioning'
import { parseFiltersParam } from '../../../shared/grid/filtersParam'
import { useSearchParamsPatch } from '../../../shared/useSearchParamsPatch'
import { columnRegistryOf } from '../../../shared/grid/columnRegistry'
import { formatDate } from '../../../shared/format'

const GRID_KEY = 'platform.dealerships'
const STATUS_TONE: Record<DealershipRead['status'], BadgeTone> = {
  pending_onboarding: 'informational',
  active: 'success',
  suspended: 'warning',
  offboarded: 'slate',
}

/**
 * KAN-914 criterion 13 (D-A-47, D-A-52) — Nexotec › Betriebe › Alle Betriebe: every customer's Betrieb, and
 * «Verwaltung öffnen», on the row and in its menu. It opens that Betrieb's Verwaltung in the employee's own
 * session (`shared/commissioning`): a banner names it until «Beenden». A Betrieb that has ended is an
 * archive and is not opened.
 *
 * Platform staff's read (`GET /v1/dealerships`), whole, so the list searches, sorts and filters in the
 * browser (ADR-158, ADR-338). The API refuses anyone else and the page says so (A-RULE-7).
 */
export function AllDealershipsPage() {
  const { t, i18n } = useTranslation()
  const navigate = useNavigate()
  const { open } = useCommissioning()
  const labels = useDataGridLabels()
  const toolbarLabels = useGridToolbarLabels()
  const conditionLabels = useFilterConditionLabels()
  const editorLabels = useFilterEditorLabels()
  const filterPanelLabels = useGridFilterPanelLabels()
  const headingFilterLabels = useHeadingFilterLabels()
  const sortedBy = useGridSortedByLabel()
  const locale = toSwissLocale(i18n.language as SupportedLanguage)
  const { density, setDensity } = useUiPreferencesContext()
  const gridPrefs = useGridPreferences(GRID_KEY, { sort: [{ field: 'name', direction: 'asc' }] })
  const [sort, setSort] = useSortInUrl(gridPrefs)
  const savedViews = useSavedViews(GRID_KEY)
  const [appliedViewId, setAppliedViewId] = useState<string | null>(null)
  const [searchParams, patchSearchParams] = useSearchParamsPatch()
  const [query, setQuery] = useState('')

  const betriebe = useQuery({ queryKey: ['platform', 'dealerships'], queryFn: allDealerships, retry: false })
  const all = useMemo(() => betriebe.data ?? [], [betriebe.data])
  const forbidden = betriebe.error instanceof ApiError && betriebe.error.status === 403

  const columns: GridColumnDef<DealershipRead>[] = useMemo(
    () => [
      {
        id: 'name',
        header: t('allDealerships.columns.name'),
        cell: ({ row }) => dealershipName(row.original),
        meta: { pinned: 'left', locked: true, width: 240, sortField: 'name', sortValue: dealershipName },
      },
      {
        id: 'legalName',
        header: t('allDealerships.columns.legalName'),
        cell: ({ row }) => row.original.legalName,
        meta: { width: 240, sortField: 'legalName', sortValue: (row) => row.legalName },
      },
      {
        id: 'place',
        header: t('allDealerships.columns.place'),
        cell: ({ row }) => dealershipPlace(row.original) || '—',
        meta: { width: 160, sortField: 'place', sortValue: dealershipPlace },
      },
      {
        id: 'uid',
        header: t('allDealerships.columns.uid'),
        cell: ({ row }) => row.original.uid ?? '—',
        meta: { width: 150, sortField: 'uid', sortValue: (row) => row.uid ?? '' },
      },
      {
        id: 'status',
        header: t('allDealerships.columns.status'),
        cell: ({ row }) => (
          <Badge tone={STATUS_TONE[row.original.status]} dot>
            {t(`offboarding.status.${row.original.status}`)}
          </Badge>
        ),
        meta: { width: 130, sortField: 'status', sortValue: (row) => DEALERSHIP_STATUSES.indexOf(row.status) },
      },
      {
        id: 'createdAt',
        header: t('allDealerships.columns.createdAt'),
        cell: ({ row }) => formatDate(row.original.createdAt, locale),
        meta: { width: 170, sortField: 'createdAt', sortValue: (row) => row.createdAt },
      },
    ],
    [t, locale],
  )
  const columnRegistry = useMemo(() => columnRegistryOf(columns), [columns])
  const columnLayout = useMemo(() => gridPrefs.columnLayout ?? defaultColumnLayout(columnRegistry), [gridPrefs.columnLayout, columnRegistry])
  const filterFields = useMemo(() => buildDealershipFilterFields(t), [t])
  const filtersParam = searchParams.get('filters')
  // A predicate from the URL or a saved view that this grid does not apply is neither applied nor shown (ADR-102).
  const predicates = useMemo(() => offeredPredicates(parseFiltersParam(filtersParam), filterFields), [filtersParam, filterFields])
  const setPredicates = (next: FilterPredicate[]) => patchSearchParams({ filters: next.length > 0 ? JSON.stringify(next) : null })
  /** A field's one filter (ADR-102) replaced, or dropped with `null`: the view is now the user's own. */
  const setFieldFilter = (fieldId: string, next: FilterPredicate | null) => {
    setPredicates([...predicates.filter((p) => p.fieldId !== fieldId), ...(next ? [next] : [])])
    setAppliedViewId(null)
  }
  const filtered = useMemo(
    () => filterDealerships(searchDealerships(all, query), predicates, filterFields, locale),
    [all, query, predicates, filterFields, locale],
  )
  const rows = useMemo(() => sortRowsInBrowser(filtered, sort, columns, locale), [filtered, sort, columns, locale])

  // The toolbar line (ADR-377 (1)): one standard view, «Alle»; the user's own views follow (KAN-1284), one the
  // grid narrowed no tab's (ADR-102).
  const applyView = (view: SavedView) => {
    setAppliedViewId(view.id)
    if (view.snapshot.sort) setSort(view.snapshot.sort)
    if (view.snapshot.columnLayout) gridPrefs.setColumnLayout(view.snapshot.columnLayout)
    setPredicates(view.snapshot.filters ?? [])
  }
  const appliedView = savedViews.views.find((v) => v.id === appliedViewId)
  const ownViewId =
    appliedView && offeredPredicates(appliedView.snapshot.filters ?? [], filterFields).length === (appliedView.snapshot.filters ?? []).length
      ? appliedView.id
      : null
  const toolbarViews: GridToolbarView[] = [
    { id: 'all', label: t('allDealerships.views.all'), count: betriebe.data ? all.length : null },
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
  /** The one filter editor (ADR-377 (2)) for a field, as a heading's sign and «Filter» open it. */
  const renderEditor = (fieldId: string, nav: { onClose: () => void; onBack?: () => void }) => {
    const field = filterFields.find((f) => f.id === fieldId)
    if (!field) return null
    const isShown = !columnLayout.hidden.includes(fieldId) && columns.some((c) => c.id === fieldId)
    const entry = columnRegistry.find((e) => e.id === fieldId)
    return (
      <FilterEditor
        field={field}
        predicate={predicates.find((p) => p.fieldId === fieldId)}
        onChange={(next) => setFieldFilter(fieldId, next)}
        sort={isShown ? { direction: sort[0]?.field === fieldId ? sort[0].direction : null, onSort: (direction) => setSort([{ field: fieldId, direction }]) } : undefined}
        onHide={
          isShown && entry && !entry.locked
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
  const clearFilters = () => {
    setQuery('')
    setPredicates([])
    setAppliedViewId(null)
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
      search={{ value: query, onChange: setQuery, placeholder: t('allDealerships.searchPlaceholder') }}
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
      onRefresh={() => void betriebe.refetch()}
      refreshing={betriebe.isRefetching}
      labels={toolbarLabels}
    />
  )

  const mayOpen = (row: DealershipRead) => row.status !== 'offboarded'
  const openVerwaltung = (row: DealershipRead) => {
    if (!mayOpen(row)) return
    open({ id: row.id, name: dealershipName(row) })
    navigate(ADMINISTRATION_MENUS[0].path)
  }
  // ADR-061: the one definition of what can be done to a Betrieb from the list.
  const rowMenu = (row: DealershipRead): RowMenuGroups => ({
    navigate: [
      {
        label: t('allDealerships.open'),
        icon: <Settings size={16} />,
        onClick: () => openVerwaltung(row),
        disabled: !mayOpen(row),
        disabledReason: mayOpen(row) ? undefined : t('allDealerships.offboarded'),
      },
    ],
  })

  if (forbidden) {
    return (
      <Alert color="yellow" icon={<ShieldCheck size={16} />} title={t('allDealerships.forbidden.title')}>
        {t('allDealerships.forbidden.body')}
      </Alert>
    )
  }
  return (
    <Stack gap="md">
      <Text size="sm" c="dimmed">
        {t('allDealerships.intro')}
      </Text>
      <DataGrid<DealershipRead>
        ariaLabel={t('allDealerships.ariaLabel')}
        columns={columns}
        rows={rows}
        getRowId={(row) => row.id}
        sort={sort}
        onSortChange={setSort}
        density={density}
        loading={betriebe.isPending}
        fetchingNextPage={false}
        hasNextPage={false}
        onLoadMore={() => {}}
        error={betriebe.isError ? t('allDealerships.loadError') : null}
        onRetry={() => void betriebe.refetch()}
        total={rows.length}
        totalIsEstimate={false}
        isFiltered={predicates.length > 0 || query.trim() !== ''}
        labels={{ ...labels, sortedBy }}
        toolbar={toolbar}
        headingFilters={{
          columnIds: new Set(filterFields.map((f) => f.id)),
          filteredIds: new Set(predicates.map((p) => p.fieldId)),
          renderEditor: (columnId, onClose) => renderEditor(columnId, { onClose }),
          labels: headingFilterLabels,
        }}
        emptyState={{ icon: <Store size={24} />, title: t('allDealerships.empty.title'), description: t('allDealerships.empty.description') }}
        emptyFilteredState={{
          icon: <Store size={24} />,
          title: t('allDealerships.emptyFiltered.title'),
          description: t('allDealerships.emptyFiltered.description'),
          action: (
            <Button variant="default" onClick={clearFilters}>
              {t('allDealerships.emptyFiltered.action')}
            </Button>
          ),
        }}
        rowActions={rowMenu}
        onRowActivate={openVerwaltung}
        columnLayout={columnLayout}
        onColumnLayoutChange={gridPrefs.setColumnLayout}
      />
    </Stack>
  )
}
