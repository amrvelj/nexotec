import { useMemo, useState } from 'react'
import { Alert, Group, Stack, Text, Title } from '@mantine/core'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Link, useNavigate } from 'react-router-dom'
import { MapPin } from 'lucide-react'
import {
  Badge,
  DataGrid,
  FilterEditor,
  type FilterPredicate,
  GridFilterPanel,
  gridFilterChips,
  GridToolbar,
  type GridToolbarView,
  offeredPredicates,
  type SavedView,
  toggleColumnVisibility,
  defaultColumnLayout,
  useSetBreadcrumb,
  type ColumnRegistryEntry,
  type GridColumnDef,
  PrimaryActionButton,
  sortRowsInBrowser,
} from '@nexotec/ui-kit'
import { api } from '../api/client'
import type { HolidayCalendarList, LocationList, LocationRead } from '../api/types'
import { useAuth } from '../auth/AuthContext'
import { useCanWrite } from '../auth/useCanWrite'
import { LocationCreateDialog, DeactivateLocationDialog } from '../components/locations/LocationDialogs'
import { addressLine, buildLocationFilterFields, filterLocations, holidayCalendarsKey, labelIn, locationsKey } from '../components/locations/locationOptions'
import { useLocationRowMenu } from '../components/locations/useLocationRowMenu'
import { useGridToolbarLabels } from '../hooks/useGridToolbarLabels'
import { useFilterEditorLabels } from '../hooks/useFilterEditorLabels'
import { useGridFilterPanelLabels, useGridSortedByLabel, useHeadingFilterLabels } from '../hooks/useGridFilterLabels'
import { useViewsAndFiltersLabels } from '../hooks/useViewsAndFiltersLabels'
import { useSavedViews } from '../hooks/useSavedViews'
import { useSearchParamsPatch } from '../shared/useSearchParamsPatch'
import { parseFiltersParam } from '../shared/filtersParam'
import { useDataGridLabels } from '../hooks/useDataGridLabels'
import { useRowMenuLinkLabels } from '../hooks/useRowMenuLinkLabels'
import { useGridPreferences } from '../hooks/useGridPreferences'
import { useSortInUrl } from '../hooks/useSortInUrl'
import { useUiPreferencesContext } from '../hooks/UiPreferencesContext'
import { toSwissLocale, type SupportedLanguage } from '../i18n'
import { formatDateOnly, formatDateTime } from '../utils/format'

const GRID_KEY = 'administration.locations.list'

/** The letterhead override on one line, as its cell shows it. */
const letterheadLine = (location: LocationRead) => location.letterheadAddressOverride?.replace(/\s*\n\s*/g, ', ') ?? null

/**
 * Dealer Administration › Locations (KAN-204; PRD Locations, D-A-02,
 * FR-A-03, A-RULE-1): the Betrieb's sites, active and deactivated, each
 * opening its own screen. Any role reads; the manager creates, deactivates
 * and activates (the actions are hidden from a role without the write,
 * KAN-430). Every stored field is a column (ADR-060), a subset visible by
 * default, the layout the user's own («Ansicht»). A Betrieb has a
 * handful of sites, so the grid holds them all in the API's name order — no
 * paging, no server sort. Every column sorts in the browser (KAN-947,
 * ADR-158): by the value its cell shows (a date by its ISO value), empty
 * last, the sort in the URL; no sort keeps the API's name order.
 */
export function LocationsListPage() {
  const { t, i18n } = useTranslation()
  useSetBreadcrumb([t('shell.nav.administration'), t('locations.title')])
  const navigate = useNavigate()
  const { activeDealership } = useAuth()
  const dealershipId = activeDealership?.id ?? ''
  const canWrite = useCanWrite('locations')
  const { density, setDensity } = useUiPreferencesContext()
  const labels = useDataGridLabels()
  const rowMenuLinkLabels = useRowMenuLinkLabels()
  const toolbarLabels = useGridToolbarLabels()
  const conditionLabels = useViewsAndFiltersLabels().filters
  const editorLabels = useFilterEditorLabels()
  const filterPanelLabels = useGridFilterPanelLabels()
  const headingFilterLabels = useHeadingFilterLabels()
  const sortedBy = useGridSortedByLabel()
  const savedViews = useSavedViews(GRID_KEY)
  const [appliedViewId, setAppliedViewId] = useState<string | null>(null)
  const [searchParams, patchUrl] = useSearchParamsPatch()
  const gridPrefs = useGridPreferences(GRID_KEY, { sort: [] })
  const [sort, setSort] = useSortInUrl(gridPrefs)
  const locale = toSwissLocale(i18n.language as SupportedLanguage)
  const [creating, setCreating] = useState(false)

  const locations = useQuery({
    queryKey: locationsKey(dealershipId),
    queryFn: () => api.get<LocationList>(`/dealerships/${dealershipId}/locations`),
    enabled: dealershipId !== '',
  })
  const calendars = useQuery({ queryKey: holidayCalendarsKey, queryFn: () => api.get<HolidayCalendarList>('/holiday-calendars') })
  const items = useMemo(() => locations.data?.items ?? [], [locations.data])
  const activeCount = items.filter((r) => r.isActive).length
  const menu = useLocationRowMenu(dealershipId, activeCount)

  const calendarLabel = useMemo(() => {
    const byId = new Map((calendars.data?.items ?? []).map((c) => [c.id, labelIn(c, i18n.language)]))
    return (id: string | null) => (id ? byId.get(id) ?? '' : '')
  }, [calendars.data, i18n.language])

  const typesLabel = useMemo(
    () => (location: LocationRead) => location.locationTypes.map((type) => t(`locations.types.${type}`)).join(', '),
    [t],
  )

  const columns: GridColumnDef<LocationRead>[] = useMemo(
    () => [
      {
        id: 'name',
        header: t('locations.columns.name'),
        cell: ({ row }) => row.original.name,
        meta: { locked: true, columnLabel: t('locations.columns.name'), sortField: 'name', sortValue: (r) => r.name },
      },
      { id: 'code', header: t('locations.columns.code'), cell: ({ row }) => row.original.code ?? '—', meta: { mono: true, sortField: 'code', sortValue: (r) => r.code } },
      {
        id: 'types',
        header: t('locations.columns.types'),
        cell: ({ row }) => typesLabel(row.original) || '—',
        meta: { sortField: 'types', sortValue: typesLabel },
      },
      { id: 'address', header: t('locations.columns.address'), cell: ({ row }) => addressLine(row.original) || '—', meta: { sortField: 'address', sortValue: (r) => addressLine(r) } },
      { id: 'canton', header: t('locations.columns.canton'), cell: ({ row }) => row.original.addressCanton ?? '—', meta: { sortField: 'canton', sortValue: (r) => r.addressCanton } },
      {
        id: 'country',
        header: t('locations.columns.country'),
        cell: ({ row }) => row.original.addressCountry ?? '—',
        meta: { defaultVisible: false, sortField: 'country', sortValue: (r) => r.addressCountry },
      },
      { id: 'phone', header: t('locations.columns.phone'), cell: ({ row }) => row.original.phone ?? '—', meta: { mono: true, sortField: 'phone', sortValue: (r) => r.phone } },
      {
        id: 'contactPerson',
        header: t('locations.columns.contactPerson'),
        cell: ({ row }) => row.original.contactPerson ?? '—',
        meta: { defaultVisible: false, sortField: 'contactPerson', sortValue: (r) => r.contactPerson },
      },
      { id: 'email', header: t('locations.columns.email'), cell: ({ row }) => row.original.email ?? '—', meta: { defaultVisible: false, sortField: 'email', sortValue: (r) => r.email } },
      { id: 'leadEmail', header: t('locations.columns.leadEmail'), cell: ({ row }) => row.original.leadEmail ?? '—', meta: { sortField: 'leadEmail', sortValue: (r) => r.leadEmail } },
      {
        id: 'geo',
        header: t('locations.columns.geo'),
        cell: ({ row }) =>
          row.original.geoLat !== null && row.original.geoLng !== null ? `${row.original.geoLat.toFixed(6)}, ${row.original.geoLng.toFixed(6)}` : '—',
        meta: { mono: true, defaultVisible: false, sortField: 'geo', sortValue: (r) => (r.geoLat !== null && r.geoLng !== null ? r.geoLat : null) },
      },
      {
        id: 'holidayCalendar',
        header: t('locations.columns.holidayCalendar'),
        cell: ({ row }) => calendarLabel(row.original.holidayCalendarId) || '—',
        meta: { sortField: 'holidayCalendar', sortValue: (r) => calendarLabel(r.holidayCalendarId) },
      },
      {
        id: 'letterhead',
        header: t('locations.columns.letterhead'),
        cell: ({ row }) => letterheadLine(row.original) ?? '—',
        meta: { defaultVisible: false, sortField: 'letterhead', sortValue: letterheadLine },
      },
      {
        id: 'validFrom',
        header: t('locations.columns.validFrom'),
        cell: ({ row }) => (row.original.validFrom ? formatDateOnly(row.original.validFrom, locale) : '—'),
        meta: { sortField: 'validFrom', sortValue: (r) => r.validFrom },
      },
      {
        id: 'validTo',
        header: t('locations.columns.validTo'),
        cell: ({ row }) => (row.original.validTo ? formatDateOnly(row.original.validTo, locale) : '—'),
        meta: { sortField: 'validTo', sortValue: (r) => r.validTo },
      },
      {
        id: 'status',
        header: t('locations.columns.status'),
        cell: ({ row }) =>
          row.original.isActive ? (
            <Badge tone="success" dot>
              {t('locations.status.active')}
            </Badge>
          ) : (
            <Badge tone="slate" dot>
              {t('locations.status.inactive')}
            </Badge>
          ),
        meta: { sortField: 'status', sortValue: (r) => t(r.isActive ? 'locations.status.active' : 'locations.status.inactive') },
      },
      {
        id: 'updatedAt',
        header: t('locations.columns.updatedAt'),
        cell: ({ row }) => formatDateTime(row.original.updatedAt, locale),
        meta: { defaultVisible: false, sortField: 'updatedAt', sortValue: (r) => r.updatedAt },
      },
    ],
    [t, calendarLabel, locale, typesLabel],
  )
  // KAN-1207 (UIR-04): every column filters, in the browser as the list sorts (ADR-338), on what its cell shows.
  const filterFields = useMemo(() => buildLocationFilterFields(t), [t])
  // A predicate from the URL or a saved view that this grid does not apply is neither applied nor shown (ADR-102).
  const filtersParam = searchParams.get('filters')
  const predicates = useMemo(() => offeredPredicates(parseFiltersParam(filtersParam), filterFields), [filtersParam, filterFields])
  const setPredicates = (next: FilterPredicate[]) => patchUrl({ filters: next.length > 0 ? JSON.stringify(next) : null })
  /** A field's one filter (ADR-102) replaced, or dropped with `null`: the view is now the user's own. */
  const setFieldFilter = (fieldId: string, next: FilterPredicate | null) => {
    setPredicates([...predicates.filter((p) => p.fieldId !== fieldId), ...(next ? [next] : [])])
    setAppliedViewId(null)
  }
  const shown = useMemo(
    () => ({
      types: typesLabel,
      address: addressLine,
      geo: (r: LocationRead) => (r.geoLat !== null && r.geoLng !== null ? `${r.geoLat.toFixed(6)}, ${r.geoLng.toFixed(6)}` : null),
      holidayCalendar: (r: LocationRead) => calendarLabel(r.holidayCalendarId),
      letterhead: letterheadLine,
    }),
    [typesLabel, calendarLabel],
  )
  const rows = useMemo(
    () => sortRowsInBrowser(filterLocations(items, predicates, filterFields, shown, locale), sort, columns, locale),
    [items, predicates, filterFields, shown, sort, columns, locale],
  )

  const columnRegistry: ColumnRegistryEntry[] = useMemo(
    () =>
      columns.map((c) => ({
        id: String(c.id),
        label: typeof c.header === 'string' ? c.header : String(c.id),
        defaultVisible: c.meta?.defaultVisible ?? true,
        locked: c.meta?.locked,
      })),
    [columns],
  )
  const columnLayout = useMemo(() => gridPrefs.columnLayout ?? defaultColumnLayout(columnRegistry), [gridPrefs.columnLayout, columnRegistry])

  // The toolbar line (ADR-377 (1)): one standard view, «Alle», with the Standorte the Betrieb has; the user's own
  // views follow (KAN-1284); one whose filters the grid narrowed is no tab's (ADR-102). No search box (ADR-418):
  // the list never searched.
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
    { id: 'all', label: t('locations.views.all'), count: locations.data ? items.length : null },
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
      onRefresh={() => {
        void locations.refetch()
        void calendars.refetch()
      }}
      refreshing={locations.isRefetching || calendars.isRefetching}
      labels={toolbarLabels}
    />
  )

  return (
    <Stack gap="md">
      <Group justify="space-between" align="flex-start">
        <div>
          <Title order={2}>{t('locations.title')}</Title>
          <Text c="dimmed" fz="sm">
            {t('locations.subtitle')}
          </Text>
        </div>
        <Group gap="sm">
          {canWrite && (
            <PrimaryActionButton onClick={() => setCreating(true)}>{t('locations.new')}</PrimaryActionButton>
          )}
        </Group>
      </Group>
      {locations.isError && (
        <Alert color="red" role="alert">
          {t('locations.loadError')}
        </Alert>
      )}
      {menu.error && menu.pending === null && (
        <Alert color="red" role="alert" withCloseButton closeButtonLabel={t('common.dismiss')} onClose={menu.clearError}>
          {menu.error}
        </Alert>
      )}
      <DataGrid<LocationRead>
        columns={columns}
        rows={rows}
        getRowId={(row) => row.id}
        sort={sort}
        onSortChange={setSort}
        density={density}
        rowHref={(row) => `/administration/locations/${row.id}`}
        rowMenuLinkLabels={rowMenuLinkLabels}
        linkComponent={Link}
        loading={locations.isLoading}
        fetchingNextPage={false}
        hasNextPage={false}
        onLoadMore={() => {}}
        total={rows.length}
        totalIsEstimate={false}
        isFiltered={predicates.length > 0}
        labels={{ ...labels, sortedBy }}
        toolbar={toolbar}
        headingFilters={{
          columnIds: new Set(filterFields.map((f) => f.id)),
          filteredIds: new Set(predicates.map((p) => p.fieldId)),
          renderEditor: (columnId, onClose) => renderEditor(columnId, { onClose }),
          labels: headingFilterLabels,
        }}
        emptyState={{ icon: <MapPin size={24} />, title: t('locations.empty.title'), description: t('locations.empty.description') }}
        rowActions={menu.groups}
        columnLayout={columnLayout}
        onColumnLayoutChange={gridPrefs.setColumnLayout}
      />
      <LocationCreateDialog
        opened={creating}
        onClose={() => setCreating(false)}
        dealershipId={dealershipId}
        onCreated={(created) => {
          setCreating(false)
          navigate(`/administration/locations/${created.id}`)
        }}
      />
      <DeactivateLocationDialog location={menu.pending} onCancel={menu.cancel} onConfirm={menu.confirm} saving={menu.saving} error={menu.error} />
    </Stack>
  )
}
