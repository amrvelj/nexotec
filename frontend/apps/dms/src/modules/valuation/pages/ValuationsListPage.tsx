import { useEffect, useMemo, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { Alert, Button, Group, Stack, Title } from '@mantine/core'
import { useDebouncedValue } from '@mantine/hooks'
import { useInfiniteQuery, useQuery, useQueryClient } from '@tanstack/react-query'
import { CarFront, ExternalLink } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import {
  ActionBar,
  ColumnConfigPanel,
  type ColumnRegistryEntry,
  DataGrid,
  defaultColumnLayout,
  type FilterPredicate,
  type GridColumnDef,
  offeredPredicates,
  OverviewShellRegion,
  type SavedView,
  type SortSpec,
  sortSpecFromQueryParam,
  sortSpecToQueryParam,
  useSetBreadcrumb,
  ValuationStatusBadge,
  ViewsAndFilters,
} from '@nexotec/ui-kit'
import { api } from '../../../api/client'
import { buildValuationRowMenu } from '../components/valuationRowMenu'
import { ValuationRevertUseDialog } from '../components/ValuationRevertUseDialog'
import { ValuationAttachContactDialog } from '../components/ValuationAttachContactDialog'
import { useCanWrite } from '../../../auth/useCanWrite'
import { useAuth } from '../../../auth/AuthContext'
import { useCreateOfferFromValuation } from '../hooks/useCreateOfferFromValuation'
import { CreateOfferFromValuationAlert } from '../components/CreateOfferFromValuationAlert'
import { ValuationSourceMarker } from '../components/ValuationSourceMarker'
import { NewValuationButton } from '../components/NewValuationButton'
import { useGridPreferences } from '../../../hooks/useGridPreferences'
import { useColumnPanelLabels } from '../../../hooks/useColumnPanelLabels'
import { useViewsAndFiltersLabels } from '../../../hooks/useViewsAndFiltersLabels'
import { useIdempotencyKey } from '../../../hooks/useIdempotencyKey'
import { useSavedViews } from '../../../hooks/useSavedViews'
import { useUiPreferencesContext } from '../../../hooks/UiPreferencesContext'
import { toSwissLocale, type SupportedLanguage } from '../../../i18n'
import { formatCurrencyChf, formatDate, formatDateOnly, formatDateTime, formatKilometres } from '../../../utils/format'
import { applyValuationFilters, buildValuationFilterFields, translatedValuationStatusLabel } from '../valuationOptions'
import type { GridSchemaRead, ValuationPage, ValuationRead } from '../../../api/types'
import { sortableFieldsOf } from '../../../shared/gridSchema'
import { formatPlate } from '../../../shared/plate'
import { useActionBarLabels } from '../../../hooks/useActionBarLabels'
import { apiRefusalText } from '../../../utils/apiRefusal'
import { useDataGridLabels } from '../../../hooks/useDataGridLabels'
import { useRowMenuLinkLabels } from '../../../hooks/useRowMenuLinkLabels'
import { useSearchParamsPatch } from '../../../shared/useSearchParamsPatch'
import { VIN_LENGTH } from '../../../utils/vin'
import { parseFiltersParam } from '../../../shared/filtersParam'

const GRID_KEY = 'valuations.list'
const DEFAULT_SORT: SortSpec[] = [{ field: 'createdAt', direction: 'desc' }]

// Confirmed live: Alle / Gültig / Läuft ab / Abgelaufen / Ohne Kunde / Meine.
type Chip = 'all' | 'valid' | 'expiring_soon' | 'expired' | 'unattached' | 'mine'

function vehicleLabel(row: ValuationRead): string {
  return [row.vehicleMake, row.vehicleModel, row.vehicleTrim].filter(Boolean).join(' ') || row.vehicleVin || '—'
}


/**
 * The valuations list. KAN-461 PR-4a: on the list-query layer (ADR-179) — every
 * column sorts server-side, the sortable headers, the filter fields and the default
 * visibility are the served schema's (`…/valuations/grid-schema`), a column's id is
 * its schema field; each filter is sent as `filter=field:op[:value]`, beside the chips
 * and the search. Every fact of the valuation is a column (ADR-060), the plate as it
 * was typed on the valuation included, shown by default (Anto, 2026-12-15, KAN-461).
 */
export function ValuationsListPage() {
  const { t, i18n } = useTranslation()
  const dataGridLabels = useDataGridLabels()
  const rowMenuLinkLabels = useRowMenuLinkLabels()
  const locale = toSwissLocale(i18n.language as SupportedLanguage)
  useSetBreadcrumb([t('shell.nav.valuations')])
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const markUsedKey = useIdempotencyKey()
  // KAN-253 — «Verwendung aufheben», the dealer manager's correction.
  const canRevertUse = useCanWrite('valuation_use_reversal')
  const [revertUseOf, setRevertUseOf] = useState<ValuationRead | null>(null)
  // KAN-928 — «Kontakt zuordnen», the detail's overflow item in the row menu too (ADR-061).
  const canWriteValuations = useCanWrite('valuations')
  const [attachContactOf, setAttachContactOf] = useState<ValuationRead | null>(null)
  // KAN-569 — the row menu's «Offerte aus dieser Bewertung erstellen», the
  // detail's alternative (ADR-061: one definition, buildValuationRowMenu).
  const canWriteOffers = useCanWrite('sales_offers')
  const salesEntitled = useAuth().entitlements.includes('sales')
  const createOffer = useCreateOfferFromValuation()
  const { density, setDensity } = useUiPreferencesContext()
  const gridPrefs = useGridPreferences(GRID_KEY, { sort: DEFAULT_SORT })
  const savedViews = useSavedViews(GRID_KEY)
  const [searchParams, patchSearchParams] = useSearchParamsPatch()

  // The served registry: which headers sort, which fields filter, which columns show by default.
  // Fetched once; the list waits for it, so a link's sort is neither dropped nor sent unchecked meanwhile.
  const { data: gridSchema, isError: schemaFailed, refetch: refetchSchema } = useQuery({
    queryKey: ['grid-schema', 'valuations'],
    queryFn: () => api.get<GridSchemaRead>('/valuations/grid-schema'),
    staleTime: Infinity,
  })
  const sortableFields = useMemo(() => sortableFieldsOf(gridSchema), [gridSchema])
  // A sort from the URL (hand-edited, or a stale link) keeps only the fields the API sorts by.
  const sort = (searchParams.get('sort') ? sortSpecFromQueryParam(searchParams.get('sort')) : gridPrefs.sort).filter((s) =>
    sortableFields.has(s.field),
  )
  const chip = (searchParams.get('chip') as Chip | null) ?? 'all'
  const urlPredicates = parseFiltersParam(searchParams.get('filters'))

  const updateUrl = patchSearchParams

  const setSort = (next: SortSpec[]) => {
    gridPrefs.setSort(next)
    updateUrl({ sort: sortSpecToQueryParam(next) ?? null })
  }
  const setPredicates = (next: FilterPredicate[]) => {
    updateUrl({ filters: next.length > 0 ? JSON.stringify(next) : null })
  }
  // The filter fields are the served schema's; empty until it has arrived (the list waits for it).
  const filterFields = useMemo(() => buildValuationFilterFields(t, gridSchema), [t, gridSchema])
  // KAN-458: a predicate from the URL or a saved view this grid does not offer is neither sent nor shown.
  const predicates = offeredPredicates(urlPredicates, filterFields)

  const [query, setQuery] = useState(() => searchParams.get('q') ?? '')
  const [debouncedQuery] = useDebouncedValue(query, 250)
  useEffect(() => {
    updateUrl({ q: debouncedQuery || null })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [debouncedQuery])

  const [appliedViewId, setAppliedViewId] = useState<string | null>(null)
  const [actionError, setActionError] = useState<string | null>(null)
  const sortParam = sortSpecToQueryParam(sort)

  const { data, fetchNextPage, hasNextPage, isFetchingNextPage, isLoading, isError, refetch, isRefetching } =
    useInfiniteQuery({
      queryKey: ['valuations', GRID_KEY, debouncedQuery, sortParam, predicates, chip],
      queryFn: async ({ pageParam }: { pageParam: string | null }) => {
        const params = new URLSearchParams()
        if (debouncedQuery) params.set('q', debouncedQuery)
        if (sortParam) params.set('sort', sortParam)
        if (chip !== 'all') params.set('chip', chip)
        applyValuationFilters(params, predicates, filterFields)
        params.set('limit', '50')
        if (pageParam) params.set('cursor', pageParam)
        return api.get<ValuationPage>(`/valuations?${params.toString()}`)
      },
      initialPageParam: null as string | null,
      getNextPageParam: (lastPage) => lastPage.nextCursor,
      enabled: gridSchema !== undefined,
    })

  const rows = useMemo(() => data?.pages.flatMap((page) => page.items) ?? [], [data])
  const total = data?.pages[0]?.total ?? null
  const totalIsEstimate = data?.pages[0]?.totalIsEstimate ?? false

  const columns: GridColumnDef<ValuationRead>[] = useMemo(
    () => [
      {
        id: 'valuationNumber',
        header: t('valuationsList.columns.number'),
        cell: ({ row }) => row.original.valuationNumber,
        meta: { pinned: 'left', mono: true, locked: true },
      },
      {
        id: 'vehicle',
        header: t('valuationsList.columns.vehicle'),
        cell: ({ row }) => vehicleLabel(row.original),
      },
      {
        // Anto, 2026-12-15 (KAN-461): the plate typed on the valuation, shown in the register's spelling.
        id: 'vehiclePlate',
        header: t('valuationsList.columns.plate'),
        cell: ({ row }) => (row.original.vehiclePlate ? formatPlate(row.original.vehiclePlate) : '—'),
        meta: { mono: true },
      },
      {
        id: 'contactLabel',
        header: t('valuationsList.columns.contact'),
        cell: ({ row }) => row.original.contactLabel ?? t('valuationsList.noContact'),
      },
      {
        id: 'mileage',
        header: t('valuationsList.columns.mileage'),
        cell: ({ row }) => (row.original.mileage != null ? formatKilometres(row.original.mileage) : '—'),
        meta: { align: 'right' },
      },
      {
        id: 'finalOffer',
        header: t('valuationsList.columns.finalOffer'),
        cell: ({ row }) => (row.original.finalOffer == null ? '—' : formatCurrencyChf(Number(row.original.finalOffer))),
        meta: { align: 'right' },
      },
      {
        id: 'source',
        header: t('valuationsList.columns.source'),
        cell: ({ row }) => <ValuationSourceMarker source={row.original.source} />,
      },
      {
        id: 'status',
        header: t('valuationsList.columns.status'),
        cell: ({ row }) => <ValuationStatusBadge status={row.original.status} label={translatedValuationStatusLabel(t, row.original.status)} />,
      },
      {
        id: 'validUntil',
        header: t('valuationsList.columns.validUntil'),
        cell: ({ row }) => formatDate(row.original.validUntil, locale),
        meta: { align: 'right' },
      },
      // KAN-190 (ADR-060): the configuration's label, rule 2's copy on the valuation.
      {
        id: 'configurationLabel',
        header: t('valuationsList.columns.configuration'),
        cell: ({ row }) => row.original.configurationLabel ?? '—',
      },
      // KAN-461 PR-4a (ADR-060): the valuation's other facts — the served schema hides them by default.
      {
        id: 'vehicleMake',
        header: t('valuationsList.columns.make'),
        cell: ({ row }) => row.original.vehicleMake ?? '',
      },
      {
        id: 'vehicleModel',
        header: t('valuationsList.columns.model'),
        cell: ({ row }) => row.original.vehicleModel ?? '',
      },
      {
        id: 'vehicleTrim',
        header: t('valuationsList.columns.trim'),
        cell: ({ row }) => row.original.vehicleTrim ?? '',
      },
      {
        id: 'vehicleVin',
        header: t('valuationsList.columns.vin'),
        cell: ({ row }) => row.original.vehicleVin ?? '',
        meta: { mono: true, fitChars: VIN_LENGTH },
      },
      {
        id: 'vehicleFirstRegistration',
        header: t('valuationsList.columns.firstRegistration'),
        cell: ({ row }) => (row.original.vehicleFirstRegistration ? formatDateOnly(row.original.vehicleFirstRegistration, locale) : ''),
        meta: { align: 'right' },
      },
      {
        id: 'providerValue',
        header: t('valuationsList.columns.providerValue'),
        cell: ({ row }) => (row.original.providerValue != null ? formatCurrencyChf(Number(row.original.providerValue)) : ''),
        meta: { align: 'right' },
      },
      {
        id: 'note',
        header: t('valuationsList.columns.note'),
        cell: ({ row }) => row.original.note ?? '',
      },
      {
        id: 'validFrom',
        header: t('valuationsList.columns.validFrom'),
        cell: ({ row }) => formatDateOnly(row.original.validFrom, locale),
        meta: { align: 'right' },
      },
      {
        id: 'usedAt',
        header: t('valuationsList.columns.usedAt'),
        cell: ({ row }) => (row.original.usedAt ? formatDateTime(row.original.usedAt, locale) : ''),
        meta: { align: 'right' },
      },
      {
        id: 'createdAt',
        header: t('valuationsList.columns.createdAt'),
        cell: ({ row }) => formatDateTime(row.original.createdAt, locale),
        meta: { align: 'right' },
      },
      {
        id: 'updatedAt',
        header: t('valuationsList.columns.updatedAt'),
        cell: ({ row }) => formatDateTime(row.original.updatedAt, locale),
        meta: { align: 'right' },
      },
    ],
    [t, locale]
  )

  // Default visibility is the served registry's — a column it does not show by default is one click away.
  const defaultVisible = useMemo(() => new Map((gridSchema?.fields ?? []).map((f) => [f.field, f.defaultVisible])), [gridSchema])
  const columnRegistry: ColumnRegistryEntry[] = useMemo(
    () =>
      columns.map((c) => ({
        id: String(c.id),
        label: typeof c.header === 'string' ? c.header : String(c.id),
        defaultVisible: defaultVisible.get(String(c.id)) ?? false,
        locked: c.meta?.locked,
      })),
    [columns, defaultVisible]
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

  const isFiltered = debouncedQuery.length > 0 || predicates.length > 0 || chip !== 'all'
  const currentViewName =
    (appliedViewId && savedViews.views.find((v) => v.id === appliedViewId)?.name) || t('valuationsList.allView')

  const rowHref = (row: ValuationRead) => `/valuations/${row.id}`

  // KAN-266 — passes its valuation as the request: a retry for the same row
  // keeps its key and replays the first stamp, another row gets a new key.
  // KAN-273 (ADR-035): a refused stamp says so above the grid.
  const markUsed = async (valuation: ValuationRead) => {
    setActionError(null)
    try {
      const path = `/valuations/${valuation.id}/mark-used`
      await api.post(path, undefined, { 'If-Match': String(valuation.version), ...markUsedKey.headers([path]) })
      markUsedKey.renew()
      await queryClient.invalidateQueries({ queryKey: ['valuations'] })
    } catch (err) {
      setActionError(apiRefusalText(t, err, 'valuationsList.markUsedError'))
    }
  }

  return (
    <Stack gap="md">
      <Group justify="space-between">
        <Title order={2}>{t('valuationsList.title')}</Title>
        <NewValuationButton answersCreateRequest />
      </Group>

      {actionError && (
        <Alert color="red" role="alert" withCloseButton closeButtonLabel={t('common.dismiss')} onClose={() => setActionError(null)}>
          {actionError}
        </Alert>
      )}
      {createOffer.error && <CreateOfferFromValuationAlert error={createOffer.error} onDismiss={createOffer.dismiss} />}

      <Group gap="xs">
        {(['all', 'valid', 'expiring_soon', 'expired', 'unattached', 'mine'] as Chip[]).map((c) => (
          <Button
            key={c}
            variant={chip === c ? 'filled' : 'default'}
            size="xs"
            onClick={() => updateUrl({ chip: c === 'all' ? null : c })}
          >
            {t(`valuationsList.chips.${c}`)}
          </Button>
        ))}
      </Group>

      <OverviewShellRegion
        header={<div />}
        actionBar={
          <ActionBar
            labels={actionBarLabels}
            searchValue={query}
            onSearchChange={setQuery}
            searchPlaceholder={t('valuationsList.searchPlaceholder')}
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
        }
      >
        <DataGrid<ValuationRead>
          columns={columns}
          rows={rows}
          getRowId={(row) => row.id}
          sort={sort}
          onSortChange={setSort}
          sortableFields={sortableFields}
          density={density}
          rowHref={rowHref}
          rowMenuLinkLabels={rowMenuLinkLabels}
          linkComponent={Link}
          // A failed schema read is said, never an endless skeleton (as the workshop orders, KAN-848).
          loading={!schemaFailed && (isLoading || gridSchema === undefined)}
          refetching={isRefetching && !isLoading}
          fetchingNextPage={isFetchingNextPage}
          hasNextPage={Boolean(hasNextPage)}
          onLoadMore={() => fetchNextPage()}
          error={isError || schemaFailed ? t('valuationsList.loadError') : null}
          onRetry={() => (schemaFailed ? void refetchSchema() : void refetch())}
          total={total}
          totalIsEstimate={totalIsEstimate}
          isFiltered={isFiltered}
          columnLayout={columnLayout}
          onColumnLayoutChange={gridPrefs.setColumnLayout}
          labels={dataGridLabels}
          emptyState={{
            icon: <CarFront size={24} />,
            title: t('valuationsList.emptyState.title'),
            description: t('valuationsList.emptyState.description'),
            action: (
              <NewValuationButton />
            ),
          }}
          emptyFilteredState={{
            icon: <CarFront size={24} />,
            title: t('valuationsList.emptyFilteredState.title'),
            description: t('valuationsList.emptyFilteredState.description'),
            action: (
              <Button
                variant="default"
                onClick={() => {
                  setQuery('')
                  setPredicates([])
                  updateUrl({ chip: null })
                }}
              >
                {t('valuationsList.emptyFilteredState.action')}
              </Button>
            ),
          }}
          rowActions={(row) => {
            const menu = buildValuationRowMenu(t, row, {
              onRevalue: () => navigate(`/valuations/new?supersedes=${row.id}`),
              onMarkUsed: () => void markUsed(row),
              onRevertUse: canRevertUse ? () => setRevertUseOf(row) : undefined,
              onAttachContact: canWriteValuations ? () => setAttachContactOf(row) : undefined,
              // ADR-061: the detail's «Kontakt öffnen» and «Fahrzeug öffnen» too; from a list they navigate.
              onOpenContact: row.contactId ? () => navigate(`/contacts/${row.contactId}`) : undefined,
              onOpenVehicle: row.vehicleId ? () => navigate(`/vehicles/${row.vehicleId}`) : undefined,
              createOffer: canWriteOffers
                ? { onClick: () => void createOffer.run(row), salesEntitled }
                : undefined,
            })
            // KAN-947: «Öffnen» leads the overflow's own navigate group — spread after it, the
            // overflow's (always present) `navigate` dropped «Öffnen» from the menu.
            const open = { label: t('valuationsList.rowActions.open'), icon: <ExternalLink size={16} />, onClick: () => navigate(rowHref(row)) }
            return { ...menu.overflow, navigate: [open, ...(menu.overflow.navigate ?? [])] }
          }}
        />
      </OverviewShellRegion>
      {attachContactOf && (
        <ValuationAttachContactDialog
          opened
          onClose={() => setAttachContactOf(null)}
          valuation={attachContactOf}
          onSaved={() => void queryClient.invalidateQueries({ queryKey: ['valuations'] })}
        />
      )}
      {revertUseOf && (
        <ValuationRevertUseDialog
          opened
          onClose={() => setRevertUseOf(null)}
          valuation={revertUseOf}
          onSaved={() => void queryClient.invalidateQueries({ queryKey: ['valuations'] })}
        />
      )}
    </Stack>
  )
}
