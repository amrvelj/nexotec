import { useEffect, useMemo, useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { Alert, Button, Group, Stack, Title } from '@mantine/core'
import { useDebouncedValue } from '@mantine/hooks'
import { useInfiniteQuery, useQueryClient } from '@tanstack/react-query'
import { CarFront, ExternalLink } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import {
  ActionBar,
  ColumnConfigPanel,
  type ColumnRegistryEntry,
  DataGrid,
  defaultColumnLayout,
  type GridColumnDef,
  OverviewShellRegion,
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
import { formatCurrencyChf, formatDate, formatKilometres } from '../../../utils/format'
import { translatedValuationStatusLabel } from '../valuationOptions'
import type { ValuationPage, ValuationRead } from '../../../api/types'
import { useActionBarLabels } from '../../../hooks/useActionBarLabels'
import { apiRefusalText } from '../../../utils/apiRefusal'
import { useDataGridLabels } from '../../../hooks/useDataGridLabels'

const GRID_KEY = 'valuations.list'
const DEFAULT_SORT: SortSpec[] = [{ field: 'createdAt', direction: 'desc' }]

// Confirmed live: Alle / Gültig / Läuft ab / Abgelaufen / Ohne Kunde / Meine.
type Chip = 'all' | 'valid' | 'expiring_soon' | 'expired' | 'unattached' | 'mine'

function vehicleLabel(row: ValuationRead): string {
  return [row.vehicleMake, row.vehicleModel, row.vehicleTrim].filter(Boolean).join(' ') || row.vehicleVin || '—'
}

export function ValuationsListPage() {
  const { t, i18n } = useTranslation()
  const dataGridLabels = useDataGridLabels()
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
  const [searchParams, setSearchParams] = useSearchParams()

  const sort = searchParams.get('sort') ? sortSpecFromQueryParam(searchParams.get('sort')) : gridPrefs.sort
  const chip = (searchParams.get('chip') as Chip | null) ?? 'all'

  const updateUrl = (patch: Record<string, string | null>) => {
    setSearchParams(
      (prev) => {
        const next = new URLSearchParams(prev)
        for (const [key, value] of Object.entries(patch)) {
          if (value === null) next.delete(key)
          else next.set(key, value)
        }
        return next
      },
      { replace: true }
    )
  }

  const setSort = (next: SortSpec[]) => {
    gridPrefs.setSort(next)
    updateUrl({ sort: sortSpecToQueryParam(next) ?? null })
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
      queryKey: ['valuations', GRID_KEY, debouncedQuery, sortParam, chip],
      queryFn: async ({ pageParam }: { pageParam: string | null }) => {
        const params = new URLSearchParams()
        if (debouncedQuery) params.set('q', debouncedQuery)
        if (sortParam) params.set('sort', sortParam)
        if (chip !== 'all') params.set('chip', chip)
        params.set('limit', '50')
        if (pageParam) params.set('cursor', pageParam)
        return api.get<ValuationPage>(`/valuations?${params.toString()}`)
      },
      initialPageParam: null as string | null,
      getNextPageParam: (lastPage) => lastPage.nextCursor,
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
        meta: { sortField: 'valuationNumber', pinned: 'left', mono: true, locked: true },
      },
      {
        id: 'vehicle',
        header: t('valuationsList.columns.vehicle'),
        cell: ({ row }) => vehicleLabel(row.original),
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
        meta: { sortField: 'mileage', align: 'right' },
      },
      {
        id: 'finalOffer',
        header: t('valuationsList.columns.finalOffer'),
        cell: ({ row }) => formatCurrencyChf(Number(row.original.finalOffer)),
        meta: { sortField: 'finalOffer', align: 'right' },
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
        meta: { sortField: 'validUntil', align: 'right' },
      },
      // KAN-190 (ADR-060): the configuration's label, rule 2's copy on the valuation.
      {
        id: 'configurationLabel',
        header: t('valuationsList.columns.configuration'),
        cell: ({ row }) => row.original.configurationLabel ?? '—',
        meta: { defaultVisible: false },
      },
    ],
    [t, locale]
  )

  const columnRegistry: ColumnRegistryEntry[] = useMemo(
    () =>
      columns.map((c) => ({
        id: String(c.id),
        label: typeof c.header === 'string' ? c.header : String(c.id),
        defaultVisible: c.meta?.defaultVisible ?? true,
        locked: c.meta?.locked,
      })),
    [columns]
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

  const isFiltered = debouncedQuery.length > 0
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
        <NewValuationButton />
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
                onApplyView={(view) => {
                  setAppliedViewId(view.id)
                  if (view.snapshot.sort) setSort(view.snapshot.sort)
                  if (view.snapshot.columnLayout) gridPrefs.setColumnLayout(view.snapshot.columnLayout)
                }}
                onSaveCurrentAsView={(name) =>
                  savedViews.saveView(name, { sort, columnLayout: gridPrefs.columnLayout ?? undefined, filters: [] })
                }
                onDeleteView={savedViews.deleteView}
                onSetDefaultView={savedViews.setDefaultView}
                fields={[]}
                predicates={[]}
                onPredicatesChange={() => {}}
                onResetFilters={() => {}}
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
          density={density}
          rowHref={rowHref}
          linkComponent={Link}
          loading={isLoading}
          refetching={isRefetching && !isLoading}
          fetchingNextPage={isFetchingNextPage}
          hasNextPage={Boolean(hasNextPage)}
          onLoadMore={() => fetchNextPage()}
          error={isError ? t('valuationsList.loadError') : null}
          onRetry={() => refetch()}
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
              <Button variant="default" onClick={() => setQuery('')}>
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
              createOffer: canWriteOffers
                ? { onClick: () => void createOffer.run(row), salesEntitled }
                : undefined,
            })
            return { navigate: [{ label: t('valuationsList.rowActions.open'), icon: <ExternalLink size={16} />, onClick: () => navigate(rowHref(row)) }], ...menu.overflow }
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
