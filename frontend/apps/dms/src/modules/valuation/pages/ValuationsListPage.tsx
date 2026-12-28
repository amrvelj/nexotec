import { useEffect, useMemo, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { Alert, Button, Group, Stack } from '@mantine/core'
import { useDebouncedValue } from '@mantine/hooks'
import { useInfiniteQuery, useQueries, useQuery, useQueryClient } from '@tanstack/react-query'
import { CarFront, ExternalLink } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import {
  PageTitle,
  type ColumnRegistryEntry,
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
  type SortSpec,
  sortSpecFromQueryParam,
  sortSpecToQueryParam,
  toggleColumnVisibility,
  useSetBreadcrumb,
  ValuationStatusBadge,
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
import { useCanCreateValuation } from '../hooks/useCanCreateValuation'
import { closeOnly } from '../../../shared/closeOnly'
import { useGridPreferences } from '../../../shared/grid/useGridPreferences'
import { useFilterConditionLabels } from '../../../shared/grid/useFilterConditionLabels'
import { useGridToolbarLabels } from '../../../shared/grid/useGridToolbarLabels'
import { useFilterEditorLabels } from '../../../shared/grid/useFilterEditorLabels'
import { useGridFilterPanelLabels, useGridSortedByLabel, useHeadingFilterLabels } from '../../../shared/grid/useGridFilterLabels'
import { useIdempotencyKey } from '../../../shared/useIdempotencyKey'
import { useSavedViews } from '../../../shared/grid/useSavedViews'
import { useUiPreferencesContext } from '../../../shared/UiPreferencesContext'
import { toSwissLocale, type SupportedLanguage } from '../../../i18n'
import { formatCurrencyChf, formatDate, formatDateOnly, formatDateTime, formatKilometres } from '../../../shared/format'
import { applyValuationFilters, buildValuationFilterFields, translatedValuationStatusLabel } from '../valuationOptions'
import type { GridSchemaRead, ValuationPage, ValuationRead } from '../../../api/types'
import { useReadsWithPrices } from '../../../auth/useReadsWithPrices'
import { defaultVisibilityOf } from '../../../shared/grid/gridDefaults'
import { shownColumns, sortableFieldsOf } from '../../../shared/grid/gridSchema'
import { formatPlate } from '../../../shared/plate'
import { apiRefusalText } from '../../../shared/apiRefusal'
import { useDataGridLabels } from '../../../shared/grid/useDataGridLabels'
import { useRowMenuLinkLabels } from '../../../shared/grid/useRowMenuLinkLabels'
import { useSearchParamsPatch } from '../../../shared/useSearchParamsPatch'
import { VIN_LENGTH } from '../../../shared/vin'
import { parseFiltersParam } from '../../../shared/grid/filtersParam'

const GRID_KEY = 'valuations.list'
const DEFAULT_SORT: SortSpec[] = [{ field: 'createdAt', direction: 'desc' }]

// The list's queues, its tabs (KAN-1207, UIR-04; ADR-377 (1)) as they were its chips: one at a time,
// answered by the server's `chip` parameter, ANDed with the filters and the search. In the URL as `chip`.
const VIEWS = ['all', 'valid', 'expiring_soon', 'expired', 'unattached', 'mine'] as const
type Chip = (typeof VIEWS)[number]
const isChip = (value: string | null | undefined): value is Chip => VIEWS.includes(value as Chip)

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
  const canCreateValuation = useCanCreateValuation()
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
  const chipParam = searchParams.get('chip')
  const chip: Chip = isChip(chipParam) ? chipParam : 'all'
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
  /** A field's one filter (ADR-102) replaced, or dropped with `null`: the view is now the user's own. */
  const setFieldFilter = (fieldId: string, next: FilterPredicate | null) => {
    setPredicates([...predicates.filter((p) => p.fieldId !== fieldId), ...(next ? [next] : [])])
    setAppliedViewId(null)
  }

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

  // Each tab's count, a one-row read of its queue alone — never the current search or filters.
  const viewCounts = useQueries({
    queries: VIEWS.map((v) => ({
      queryKey: ['valuations', 'view-count', v],
      queryFn: () => api.get<ValuationPage>(`/valuations?${new URLSearchParams(v === 'all' ? { limit: '1' } : { chip: v, limit: '1' })}`),
    })),
    // Only the counts reach the page: a write marking every answer stale (KAN-993) re-renders
    // nothing, so a column toggle stays one grid commit (KAN-1158).
    combine: (results) => results.map((result) => (result.data ? { total: result.data.total, totalIsEstimate: result.data.totalIsEstimate } : null)),
  })

  // KAN-872: a figure withheld from the user has no column.
  const valuesShown = useReadsWithPrices('valuations')
  const columns: GridColumnDef<ValuationRead>[] = useMemo(
    () => shownColumns<GridColumnDef<ValuationRead>>([
      {
        id: 'valuationNumber',
        header: t('valuationsList.columns.number'),
        cell: ({ row }) => row.original.valuationNumber,
        meta: { pinned: 'left', mono: true, locked: true, fitChars: 9 },
      },
      {
        id: 'vehicle',
        header: t('valuationsList.columns.vehicle'),
        cell: ({ row }) => vehicleLabel(row.original),
        meta: { width: 208 },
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
        meta: { width: 168, grow: true },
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
    ], gridSchema, valuesShown ? [] : ['finalOffer']),
    [t, locale, gridSchema, valuesShown]
  )

  // Default visibility is the registry's (its bundled copy until the served one answers, KAN-946) —
  // a column it does not show by default is one click away.
  const defaultVisible = useMemo(() => defaultVisibilityOf(gridSchema, '/v1/valuations'), [gridSchema])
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
  const conditionLabels = useFilterConditionLabels()
  const toolbarLabels = useGridToolbarLabels()
  const editorLabels = useFilterEditorLabels()
  const filterPanelLabels = useGridFilterPanelLabels()
  const headingFilterLabels = useHeadingFilterLabels()
  const sortedBy = useGridSortedByLabel()

  const isFiltered = debouncedQuery.length > 0 || predicates.length > 0 || chip !== 'all'

  // An own view opens the tab it was saved on (`scope`, ADR-416), else «Alle».
  const applyOwnView = (own: SavedView) => {
    setAppliedViewId(own.id)
    if (own.snapshot.sort) gridPrefs.setSort(own.snapshot.sort)
    if (own.snapshot.columnLayout) gridPrefs.setColumnLayout(own.snapshot.columnLayout)
    const target = isChip(own.snapshot.scope) ? own.snapshot.scope : 'all'
    updateUrl({
      chip: target === 'all' ? null : target,
      sort: own.snapshot.sort ? (sortSpecToQueryParam(own.snapshot.sort) ?? null) : null,
      filters: own.snapshot.filters && own.snapshot.filters.length > 0 ? JSON.stringify(own.snapshot.filters) : null,
    })
  }
  // ADR-102: an own view the grid narrowed — a filter it does not offer, or a tab it no longer has — is
  // no tab's.
  const appliedView = savedViews.views.find((v) => v.id === appliedViewId)
  const ownViewId =
    appliedView &&
    (appliedView.snapshot.scope === undefined || isChip(appliedView.snapshot.scope)) &&
    offeredPredicates(appliedView.snapshot.filters ?? [], filterFields).length === (appliedView.snapshot.filters ?? []).length
      ? appliedView.id
      : null
  const toolbarViews: GridToolbarView[] = [
    ...VIEWS.map((v, i) => ({
      id: v,
      label: t(`valuationsList.views.${v}`),
      count: viewCounts[i]?.total ?? null,
      countIsEstimate: viewCounts[i]?.totalIsEstimate ?? false,
    })),
    ...savedViews.views.map((own) => ({ id: own.id, label: own.name, own: true, isDefault: own.isDefault })),
  ]
  const selectView = (id: string) => {
    if (isChip(id)) {
      setAppliedViewId(null)
      updateUrl({ chip: id === 'all' ? null : id })
      return
    }
    const own = savedViews.views.find((v) => v.id === id)
    if (own) applyOwnView(own)
  }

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
          shown && sortableFields.has(fieldId)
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
      activeViewId={appliedViewId ? ownViewId : chip}
      onSelectView={selectView}
      ownViews={{
        // The tab it is saved on is part of the view: opened again, it shows these rows (KAN-1181).
        onSave: (name) =>
          setAppliedViewId(
            savedViews.saveView(name, {
              sort,
              columnLayout: gridPrefs.columnLayout ?? undefined,
              filters: predicates,
              ...(chip === 'all' ? {} : { scope: chip }),
            }),
          ),
        onSetDefault: savedViews.setDefaultView,
        onDelete: (id) => {
          savedViews.deleteView(id)
          if (appliedViewId === id) setAppliedViewId(null)
        },
      }}
      search={{ value: query, onChange: setQuery, placeholder: t('valuationsList.searchPlaceholder') }}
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
      onRefresh={() => void refetch()}
      refreshing={isRefetching}
      labels={toolbarLabels}
    />
  )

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
        <PageTitle>{t('valuationsList.title')}</PageTitle>
        <NewValuationButton answersCreateRequest />
      </Group>

      {actionError && (
        <Alert color="red" role="alert" withCloseButton closeButtonLabel={t('common.dismiss')} onClose={() => setActionError(null)}>
          {actionError}
        </Alert>
      )}
      {createOffer.error && <CreateOfferFromValuationAlert error={createOffer.error} onDismiss={createOffer.dismiss} />}

        <DataGrid<ValuationRead>
          columns={columns}
          rows={rows}
          getRowId={(row) => row.id}
          sort={sort}
          onSortChange={setSort}
          sortableFields={sortableFields}
          density={density}
          toolbar={toolbar}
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
          headingFilters={{
            columnIds: new Set(filterFields.map((f) => f.id)),
            filteredIds: new Set(predicates.map((p) => p.fieldId)),
            renderEditor: (columnId, onClose) => renderEditor(columnId, { onClose }),
            labels: headingFilterLabels,
          }}
          labels={{ ...dataGridLabels, sortedBy }}
          emptyState={{
            icon: <CarFront size={24} />,
            title: t('valuationsList.emptyState.title'),
            description: t('valuationsList.emptyState.description'),
            action: canCreateValuation ? <NewValuationButton /> : undefined,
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
                  setAppliedViewId(null)
                  updateUrl({ chip: null })
                }}
              >
                {t('valuationsList.emptyFilteredState.action')}
              </Button>
            ),
          }}
          rowActions={(row) => {
            const menu = buildValuationRowMenu(t, row, {
              onRevalue: canWriteValuations ? () => navigate(`/valuations/new?supersedes=${row.id}`) : undefined,
              onMarkUsed: canWriteValuations ? () => void markUsed(row) : undefined,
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
      {attachContactOf && (
        <ValuationAttachContactDialog
          opened
          onClose={() => setAttachContactOf(closeOnly(attachContactOf))}
          valuation={attachContactOf}
          onSaved={() => void queryClient.invalidateQueries({ queryKey: ['valuations'] })}
        />
      )}
      {revertUseOf && (
        <ValuationRevertUseDialog
          opened
          onClose={() => setRevertUseOf(closeOnly(revertUseOf))}
          valuation={revertUseOf}
          onSaved={() => void queryClient.invalidateQueries({ queryKey: ['valuations'] })}
        />
      )}
    </Stack>
  )
}
