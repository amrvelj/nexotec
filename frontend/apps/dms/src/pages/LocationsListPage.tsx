import { useMemo, useState } from 'react'
import { Alert, Group, Stack, Text, Title } from '@mantine/core'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Link, useNavigate } from 'react-router-dom'
import { MapPin } from 'lucide-react'
import {
  Badge,
  DataGrid,
  GridToolbar,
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
import { addressLine, holidayCalendarsKey, labelIn, locationsKey } from '../components/locations/locationOptions'
import { useLocationRowMenu } from '../components/locations/useLocationRowMenu'
import { useGridToolbarLabels } from '../hooks/useGridToolbarLabels'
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
 * default, the layout the user's own (Columns panel). A Betrieb has a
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
  const rows = useMemo(() => sortRowsInBrowser(items, sort, columns, locale), [items, sort, columns, locale])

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
        isFiltered={false}
        labels={labels}
        // KAN-1207 (UIR-04): the toolbar line. The list has no views, no filters and no search (ADR-418):
        // «Ansicht» (row height and the columns, which the old «Spalten» button held) and refresh.
        toolbar={
          <GridToolbar
            views={[]}
            activeViewId={null}
            onSelectView={() => {}}
            density={density}
            onDensityChange={setDensity}
            columns={{ registry: columnRegistry, layout: columnLayout, onLayoutChange: gridPrefs.setColumnLayout }}
            onRefresh={() => void locations.refetch()}
            refreshing={locations.isRefetching}
            labels={toolbarLabels}
          />
        }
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
