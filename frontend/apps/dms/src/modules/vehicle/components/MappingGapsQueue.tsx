import { useEffect, useMemo, useState } from 'react'
import { Alert, Badge, Button, Select, Stack, TextInput } from '@mantine/core'
import { useDebouncedValue } from '@mantine/hooks'
import { useInfiniteQuery, useQueryClient } from '@tanstack/react-query'
import { AlertTriangle, Check } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import {
  DataGrid,
  defaultColumnLayout,
  FilterEditor,
  type FilterPredicate,
  FormDialog,
  GridFilterPanel,
  gridFilterChips,
  GridToolbar,
  type GridToolbarView,
  type GridColumnDef,
  offeredPredicates,
  type SavedView,
  sortRowsInBrowser,
  toggleColumnVisibility,
} from '@nexotec/ui-kit'
import { closeOnly } from '../../../shared/closeOnly'
import { useUiPreferencesContext } from '../../../shared/UiPreferencesContext'
import { useReferenceValueOptions } from '../../../shared/useReferenceValueOptions'
import { api } from '../../../api/client'
import { useIdempotencyKey } from '../../../shared/useIdempotencyKey'
import type { MappingGapPage, MappingGapRead } from '../../../api/types'
import { toSwissLocale, type SupportedLanguage } from '../../../i18n'
import { formatDate, formatNumber } from '../../../shared/format'
import { apiRefusalText } from '../../../shared/apiRefusal'
import { useDataGridLabels } from '../../../shared/grid/useDataGridLabels'
import { useGridToolbarLabels } from '../../../shared/grid/useGridToolbarLabels'
import { useFilterEditorLabels } from '../../../shared/grid/useFilterEditorLabels'
import { useGridFilterPanelLabels, useGridSortedByLabel, useHeadingFilterLabels } from '../../../shared/grid/useGridFilterLabels'
import { useFilterConditionLabels } from '../../../shared/grid/useFilterConditionLabels'
import { useSavedViews } from '../../../shared/grid/useSavedViews'
import { useGridPreferences } from '../../../shared/grid/useGridPreferences'
import { useSortInUrl } from '../../../shared/grid/useSortInUrl'
import { columnRegistryOf } from '../../../shared/grid/columnRegistry'
import { parseFiltersParam } from '../../../shared/grid/filtersParam'
import { useMissingFields } from '../../../shared/useMissingFields'
import { useSearchParamsPatch } from '../../../shared/useSearchParamsPatch'
import { buildMappingGapFilterFields, filterMappingGaps, searchMappingGaps } from './mappingGapFilters'

const GRID_KEY = 'vehicleMdm.mappingGaps'

interface MappingGapsQueueProps {
  /**
   * Prefix for this queue's URL params, so the grid keeps its own keys beside
   * its host page's (ADR-056): the catalogue page's tab passes `gaps` —
   * `?gapsq=` (the search, as it always was), `?gapsSort=`, `?gapsFilters=`.
   */
  paramPrefix?: string
}

/** A URL key of this grid: `sort` → `gapsSort` under the prefix `gaps`. */
function prefixed(prefix: string, name: string): string {
  return prefix ? `${prefix}${name[0].toUpperCase()}${name.slice(1)}` : name
}

/**
 * WP-5 PR-8 / FR-V-11 admin queue — every provider code ProviderCodeMap
 * couldn't resolve (app.vehicle.services.provider), never silently
 * dropped. Resolving a row here both marks it resolved and writes the
 * ProviderCodeMap row it was missing, so the same code never reappears.
 *
 * Presentational: no breadcrumb, no page title — the host screen owns
 * those (the catalogue page's «Zuordnungslücken» tab; do not fork).
 *
 * KAN-1207 (UIR-04): on the toolbar line — «Alle» and the user's own views,
 * the search, «Filter» on every column, «Ansicht» (row height, columns) and
 * refresh. The endpoint is paged and sorts nothing, so the queue sorts and
 * filters in the browser over every page (ADR-430): while a search, a filter or
 * a sort is set the remaining pages load, and the browser narrows the whole
 * result. Each lives in the URL under the grid's own key.
 *
 * The resolve dialog (KAN-77) offers only the active values of the gap's own
 * reference list — its `codeGroup` is that list's code — so a typo can never
 * become a canonical value. A refused resolve (409 already mapped / no list,
 * 422 not an active value) shows the server's message in the dialog.
 */
export function MappingGapsQueue({ paramPrefix = '' }: MappingGapsQueueProps) {
  const { t, i18n } = useTranslation()
  const dataGridLabels = useDataGridLabels()
  const toolbarLabels = useGridToolbarLabels()
  const conditionLabels = useFilterConditionLabels()
  const editorLabels = useFilterEditorLabels()
  const filterPanelLabels = useGridFilterPanelLabels()
  const headingFilterLabels = useHeadingFilterLabels()
  const sortedBy = useGridSortedByLabel()
  const savedViews = useSavedViews(GRID_KEY)
  const [appliedViewId, setAppliedViewId] = useState<string | null>(null)
  const gridPrefs = useGridPreferences(GRID_KEY, { sort: [] })
  const [sort, setSort] = useSortInUrl(gridPrefs, prefixed(paramPrefix, 'sort'))
  const locale = toSwissLocale(i18n.language as SupportedLanguage)
  const { density, setDensity } = useUiPreferencesContext()
  const queryClient = useQueryClient()
  const [searchParams, patchSearchParams] = useSearchParamsPatch()
  const filtersKey = prefixed(paramPrefix, 'filters')

  const qParam = `${paramPrefix}q`
  const [query, setQuery] = useState(() => searchParams.get(qParam) ?? '')
  const [debouncedQuery] = useDebouncedValue(query, 250)
  useEffect(() => {
    patchSearchParams({ [qParam]: debouncedQuery || null })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [debouncedQuery])

  const [resolvingGap, setResolvingGap] = useState<MappingGapRead | null>(null)
  const [valueCode, setValueCode] = useState<string | null>(null)
  const [resolving, setResolving] = useState(false)
  const [resolveError, setResolveError] = useState<string | null>(null)
  const valueOptions = useReferenceValueOptions(resolvingGap?.codeGroup ?? null)
  // KAN-266: one key per resolution — the same gap and value sent again (a
  // retry, from the same dialog or a reopened one) replays the first answer;
  // another gap or value gets a new key.
  const resolveKey = useIdempotencyKey()

  // KAN-847: the submit is never held back; it says what is missing and sends nothing.
  const missing = useMissingFields({
    valueCode: valueCode ? undefined : t('mappingGaps.resolveModal.missing.valueCode'),
  })

  const resetMissing = missing.reset
  useEffect(() => {
    if (resolvingGap) resetMissing()
  }, [resolvingGap, resetMissing])

  const openResolve = (gap: MappingGapRead) => {
    setResolvingGap(gap)
    setValueCode(null)
    setResolveError(null)
  }

  const { data, fetchNextPage, hasNextPage, isFetchingNextPage, isPending, isError, refetch, isRefetching } =
    useInfiniteQuery({
      queryKey: ['vehicle-mdm', GRID_KEY],
      queryFn: async ({ pageParam }: { pageParam: string | null }) => {
        const params = new URLSearchParams()
        params.set('resolved', 'false')
        params.set('limit', '50')
        if (pageParam) params.set('cursor', pageParam)
        return api.get<MappingGapPage>(`/vehicle-mdm/mapping-gaps?${params.toString()}`)
      },
      initialPageParam: null as string | null,
      getNextPageParam: (lastPage) => lastPage.nextCursor,
    })

  // KAN-1207: every column filters, in the browser as the queue sorts (ADR-430); the filters are in the URL.
  const filterFields = useMemo(() => buildMappingGapFilterFields(t), [t])
  const filtersParam = searchParams.get(filtersKey)
  // A predicate from the URL or a saved view that this grid does not apply is neither applied nor shown (ADR-102).
  const predicates = useMemo(() => offeredPredicates(parseFiltersParam(filtersParam), filterFields), [filtersParam, filterFields])
  const setPredicates = (next: FilterPredicate[]) => patchSearchParams({ [filtersKey]: next.length > 0 ? JSON.stringify(next) : null })
  /** A field's one filter (ADR-102) replaced, or dropped with `null`: the view is now the user's own. */
  const setFieldFilter = (fieldId: string, next: FilterPredicate | null) => {
    setPredicates([...predicates.filter((p) => p.fieldId !== fieldId), ...(next ? [next] : [])])
    setAppliedViewId(null)
  }

  // ADR-430: a search, a filter or a sort holds for the whole queue, so the remaining pages load while one is set.
  const wholeResult = debouncedQuery.trim() !== '' || predicates.length > 0 || sort.length > 0
  useEffect(() => {
    if (wholeResult && hasNextPage && !isFetchingNextPage && !isError) void fetchNextPage()
  }, [wholeResult, hasNextPage, isFetchingNextPage, isError, fetchNextPage])

  const allRows = useMemo(() => data?.pages.flatMap((page) => page.items) ?? [], [data])
  const filtered = useMemo(
    () => filterMappingGaps(searchMappingGaps(allRows, debouncedQuery), predicates, filterFields, locale),
    [allRows, debouncedQuery, predicates, filterFields, locale],
  )

  const submitResolve = async () => {
    if (!resolvingGap || !missing.guard() || !valueCode) return
    setResolving(true)
    setResolveError(null)
    try {
      const path = `/vehicle-mdm/mapping-gaps/${resolvingGap.id}/resolve`
      const body = { canonicalListCode: resolvingGap.codeGroup, canonicalValueCode: valueCode }
      await api.post(path, body, resolveKey.headers([path, body]))
      resolveKey.renew()
      setResolvingGap(closeOnly(resolvingGap))
      await queryClient.invalidateQueries({ queryKey: ['vehicle-mdm', GRID_KEY] })
    } catch (err) {
      setResolveError(apiRefusalText(t, err, 'mappingGaps.resolveModal.error'))
    } finally {
      setResolving(false)
    }
  }

  const columns: GridColumnDef<MappingGapRead>[] = useMemo(
    () => [
      {
        id: 'provider',
        header: t('mappingGaps.columns.provider'),
        cell: ({ row }) => row.original.provider,
        meta: { sortField: 'provider', sortValue: (gap) => gap.provider },
      },
      {
        id: 'vehicleKind',
        header: t('mappingGaps.columns.vehicleKind'),
        cell: ({ row }) => row.original.vehicleKind,
        meta: { sortField: 'vehicleKind', sortValue: (gap) => gap.vehicleKind },
      },
      {
        id: 'codeGroup',
        header: t('mappingGaps.columns.codeGroup'),
        cell: ({ row }) => <span style={{ fontFamily: 'monospace' }}>{row.original.codeGroup}</span>,
        meta: { sortField: 'codeGroup', sortValue: (gap) => gap.codeGroup },
      },
      {
        id: 'providerCode',
        header: t('mappingGaps.columns.providerCode'),
        cell: ({ row }) => <span style={{ fontFamily: 'monospace' }}>{row.original.providerCode}</span>,
        meta: { locked: true, sortField: 'providerCode', sortValue: (gap) => gap.providerCode },
      },
      {
        id: 'occurrences',
        header: t('mappingGaps.columns.occurrences'),
        cell: ({ row }) => <Badge variant="light">{formatNumber(row.original.occurrences)}</Badge>,
        meta: { align: 'right', sortField: 'occurrences', sortValue: (gap) => gap.occurrences },
      },
      {
        id: 'lastSeenAt',
        header: t('mappingGaps.columns.lastSeen'),
        cell: ({ row }) => formatDate(row.original.lastSeenAt, locale),
        meta: { align: 'right', sortField: 'lastSeenAt', sortValue: (gap) => gap.lastSeenAt },
      },
      {
        // The queue's one action, on every row; «Ansicht» names it, and it cannot be hidden.
        id: 'resolve',
        header: '',
        cell: ({ row }) => (
          <Button
            size="xs"
            variant="light"
            leftSection={<Check size={14} />}
            onClick={() => openResolve(row.original)}
          >
            {t('mappingGaps.resolve')}
          </Button>
        ),
        meta: { locked: true, columnLabel: t('mappingGaps.resolve') },
      },
    ],
    [t, locale],
  )
  const columnRegistry = useMemo(() => columnRegistryOf(columns), [columns])
  const columnLayout = useMemo(() => gridPrefs.columnLayout ?? defaultColumnLayout(columnRegistry), [gridPrefs.columnLayout, columnRegistry])
  // ADR-430: sorted in the browser over every page; no sort keeps the endpoint's order.
  const rows = useMemo(() => sortRowsInBrowser(filtered, sort, columns, locale), [filtered, sort, columns, locale])
  /** Pages still loading for a search, filter or sort: the result is not whole yet. */
  const completing = wholeResult && Boolean(hasNextPage) && !isError

  // The toolbar line (ADR-377 (1)): one standard view, «Alle», with every open gap; the user's own views follow
  // (KAN-1284), one the grid narrowed no tab's (ADR-102).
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
    // A count only once every page is in: the endpoint counts nothing.
    { id: 'all', label: t('mappingGaps.views.all'), count: data && !hasNextPage ? allRows.length : null },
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
  const clearAll = () => {
    setQuery('')
    setPredicates([])
    setAppliedViewId(null)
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
      search={{ value: query, onChange: setQuery, placeholder: t('mappingGaps.searchPlaceholder') }}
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

  return (
    <Stack gap="md">
      <DataGrid<MappingGapRead>
        columns={columns}
        rows={rows}
        getRowId={(row) => row.id}
        sort={sort}
        onSortChange={setSort}
        density={density}
        // An empty narrowed result is not said while pages are still loading: it may not hold for the rest.
        loading={isPending || (completing && rows.length === 0)}
        fetchingNextPage={isFetchingNextPage}
        hasNextPage={Boolean(hasNextPage)}
        onLoadMore={() => void fetchNextPage()}
        error={isError ? t('mappingGaps.loadError') : null}
        onRetry={() => refetch()}
        // A count only for a whole result: none while pages remain or after one failed to load.
        total={wholeResult && !completing && !isError ? rows.length : null}
        totalIsEstimate={false}
        isFiltered={debouncedQuery.trim().length > 0 || predicates.length > 0}
        labels={{ ...dataGridLabels, sortedBy }}
        toolbar={toolbar}
        headingFilters={{
          columnIds: new Set(filterFields.map((f) => f.id)),
          filteredIds: new Set(predicates.map((p) => p.fieldId)),
          renderEditor: (columnId, onClose) => renderEditor(columnId, { onClose }),
          labels: headingFilterLabels,
        }}
        columnLayout={columnLayout}
        onColumnLayoutChange={gridPrefs.setColumnLayout}
        emptyState={{
          icon: <AlertTriangle size={24} />,
          title: t('mappingGaps.emptyState.title'),
          description: t('mappingGaps.emptyState.description'),
        }}
        emptyFilteredState={{
          icon: <AlertTriangle size={24} />,
          title: t('mappingGaps.emptyFilteredState.title'),
          description: t('mappingGaps.emptyFilteredState.description'),
          action: (
            <Button variant="default" onClick={clearAll}>
              {t('mappingGaps.emptyFilteredState.action')}
            </Button>
          ),
        }}
      />

      <FormDialog
        opened={resolvingGap !== null}
        onClose={() => setResolvingGap(closeOnly(resolvingGap))}
        title={t('mappingGaps.resolveModal.title')}
        onSubmit={submitResolve}
        submitLabel={t('mappingGaps.resolveModal.confirm')}
        cancelLabel={t('common.cancel')}
        submitting={resolving}
      >
        <TextInput
          label={t('mappingGaps.resolveModal.gapKey')}
          value={resolvingGap ? `${resolvingGap.provider} · ${resolvingGap.vehicleKind} · ${resolvingGap.providerCode}` : ''}
          readOnly
        />
        <TextInput label={t('mappingGaps.resolveModal.listCode')} value={resolvingGap?.codeGroup ?? ''} readOnly />
        <Select
          label={t('mappingGaps.resolveModal.valueCode')}
          placeholder={t('mappingGaps.resolveModal.valuePlaceholder')}
          data={valueOptions.options}
          value={valueCode}
          onChange={(value) => {
            setValueCode(value)
            setResolveError(null)
          }}
          searchable
          nothingFoundMessage={t('mappingGaps.resolveModal.noValues')}
          disabled={valueOptions.isLoading || valueOptions.isError}
          error={
            valueOptions.isMissingList
              ? t('mappingGaps.resolveModal.noList', { codeGroup: resolvingGap?.codeGroup ?? '' })
              : valueOptions.isError
                ? t('mappingGaps.resolveModal.valuesLoadError')
                : missing.error('valueCode')
          }
          comboboxProps={{ withinPortal: true }}
          data-autofocus
        />
        {resolveError && (
          <Alert color="red" role="alert">
            {resolveError}
          </Alert>
        )}
      </FormDialog>
    </Stack>
  )
}
