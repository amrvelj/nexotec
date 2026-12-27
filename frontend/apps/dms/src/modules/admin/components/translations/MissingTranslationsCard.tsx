import { useMemo, useState } from 'react'
import { Card, Stack, Text, Title } from '@mantine/core'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import {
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
  formatNumber,
  slate,
  sortRowsInBrowser,
  type GridColumnDef,
} from '@nexotec/ui-kit'
import { api } from '../../../../api/client'
import type { MissingTranslationPage, MissingTranslationRead } from '../../../../api/types'
import { useDataGridLabels } from '../../../../shared/grid/useDataGridLabels'
import { useGridToolbarLabels } from '../../../../shared/grid/useGridToolbarLabels'
import { useFilterEditorLabels } from '../../../../shared/grid/useFilterEditorLabels'
import { useGridFilterPanelLabels, useGridSortedByLabel, useHeadingFilterLabels } from '../../../../shared/grid/useGridFilterLabels'
import { useFilterConditionLabels } from '../../../../shared/grid/useFilterConditionLabels'
import { useSavedViews } from '../../../../shared/grid/useSavedViews'
import { useGridPreferences } from '../../../../shared/grid/useGridPreferences'
import { useSortInUrl } from '../../../../shared/grid/useSortInUrl'
import { useUiPreferencesContext } from '../../../../shared/UiPreferencesContext'
import { parseFiltersParam } from '../../../../shared/grid/filtersParam'
import { useSearchParamsPatch } from '../../../../shared/useSearchParamsPatch'
import { apiRefusalText } from '../../../../shared/apiRefusal'
import { columnRegistryOf } from '../../../../shared/grid/columnRegistry'
import { formatDateTime } from '../../../../shared/format'
import { SUPPORTED_LANGUAGES, toSwissLocale, type SupportedLanguage } from '../../../../i18n'
import { buildMissingTranslationFilterFields, filterMissingTranslations } from './missingTranslationFilters'

const GRID_KEY = 'platform.translations.missing'
/** The log shares its page's URL with the UI strings: its own keys, beside their `sort` and `filters` (ADR-056). */
const FILTERS_PARAM = 'missingFilters'

/** KAN-709 — the one page the log is read in: the endpoint answers the latest
 * reports first and has no cursor (KAN-209), so the card asks for exactly this
 * many and says so whenever the answer is full: a browser sort or filter then
 * works on these only, not the whole log. */
export const MISSING_LOG_LIMIT = 100

/** KAN-209 — the `missing_translation` log (FR-A-30: "reported, never
 * rendered blank"): keys a browser rendered as the loud marker.
 *
 * KAN-516 (Anto, 2026-11-13, option C): the log is the kit's grid, sorted in
 * the browser — the endpoint answers the latest reports first, at most one
 * page, and takes no sort. Its sort is in the URL as `missingSort`, beside
 * the UI strings' own `sort`. An entry has nothing to be done to it (it is a
 * report, read here), so its rows carry no row menu.
 *
 * KAN-1207 (UIR-04): on the toolbar line — «Alle» and the user's own views,
 * «Filter» on every column (in the browser, ADR-338; in the URL as
 * `missingFilters`), «Ansicht» (row height, columns) and refresh. The
 * endpoint does not search, so the line has no search box (ADR-418). */
export function MissingTranslationsCard() {
  const { t, i18n } = useTranslation()
  const { density, setDensity } = useUiPreferencesContext()
  const labels = useDataGridLabels()
  const toolbarLabels = useGridToolbarLabels()
  const conditionLabels = useFilterConditionLabels()
  const editorLabels = useFilterEditorLabels()
  const filterPanelLabels = useGridFilterPanelLabels()
  const headingFilterLabels = useHeadingFilterLabels()
  const sortedBy = useGridSortedByLabel()
  const savedViews = useSavedViews(GRID_KEY)
  const [appliedViewId, setAppliedViewId] = useState<string | null>(null)
  const gridPrefs = useGridPreferences(GRID_KEY, { sort: [] })
  const [sort, setSort] = useSortInUrl(gridPrefs, 'missingSort')
  const [searchParams, patchSearchParams] = useSearchParamsPatch()
  const missing = useQuery({
    queryKey: ['ui-translations', 'missing'],
    queryFn: () => api.get<MissingTranslationPage>(`/platform/ui-translations/missing?limit=${MISSING_LOG_LIMIT}`),
  })
  const locale = toSwissLocale((SUPPORTED_LANGUAGES as readonly string[]).includes(i18n.language) ? (i18n.language as SupportedLanguage) : 'de')
  const items = useMemo(() => missing.data?.items ?? [], [missing.data])

  const filterFields = useMemo(() => buildMissingTranslationFilterFields(t), [t])
  const filtersParam = searchParams.get(FILTERS_PARAM)
  // A predicate from the URL or a saved view that this grid does not apply is neither applied nor shown (ADR-102).
  const predicates = useMemo(() => offeredPredicates(parseFiltersParam(filtersParam), filterFields), [filtersParam, filterFields])
  const setPredicates = (next: FilterPredicate[]) => patchSearchParams({ [FILTERS_PARAM]: next.length > 0 ? JSON.stringify(next) : null })
  /** A field's one filter (ADR-102) replaced, or dropped with `null`: the view is now the user's own. */
  const setFieldFilter = (fieldId: string, next: FilterPredicate | null) => {
    setPredicates([...predicates.filter((p) => p.fieldId !== fieldId), ...(next ? [next] : [])])
    setAppliedViewId(null)
  }
  const filtered = useMemo(() => filterMissingTranslations(items, predicates, filterFields, locale), [items, predicates, filterFields, locale])

  const columns: GridColumnDef<MissingTranslationRead>[] = useMemo(
    () => [
      {
        id: 'key',
        header: t('translations.missing.columns.key'),
        cell: ({ row }) => row.original.key,
        meta: { locked: true, mono: true, sortField: 'key', sortValue: (item) => item.key },
      },
      {
        id: 'language',
        header: t('translations.missing.columns.language'),
        cell: ({ row }) => t(`translations.languages.${row.original.language}`),
        meta: { sortField: 'language', sortValue: (item) => t(`translations.languages.${item.language}`) },
      },
      {
        id: 'count',
        header: t('translations.missing.columns.count'),
        cell: ({ row }) => formatNumber(row.original.reportCount),
        meta: { align: 'right', sortField: 'count', sortValue: (item) => item.reportCount },
      },
      {
        id: 'first',
        header: t('translations.missing.columns.first'),
        cell: ({ row }) => formatDateTime(row.original.firstReportedAt, locale),
        meta: { align: 'right', defaultVisible: false, sortField: 'first', sortValue: (item) => item.firstReportedAt },
      },
      {
        id: 'last',
        header: t('translations.missing.columns.last'),
        cell: ({ row }) => formatDateTime(row.original.lastReportedAt, locale),
        meta: { align: 'right', sortField: 'last', sortValue: (item) => item.lastReportedAt },
      },
    ],
    [t, locale],
  )
  const columnRegistry = useMemo(() => columnRegistryOf(columns), [columns])
  const columnLayout = useMemo(() => gridPrefs.columnLayout ?? defaultColumnLayout(columnRegistry), [gridPrefs.columnLayout, columnRegistry])
  const rows = useMemo(() => sortRowsInBrowser(filtered, sort, columns, locale), [filtered, sort, columns, locale])

  // The toolbar line (ADR-377 (1)): one standard view, «Alle», with the reports read; the user's own views follow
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
    { id: 'all', label: t('translations.missing.views.all'), count: missing.data ? items.length : null },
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
      onRefresh={() => void missing.refetch()}
      refreshing={missing.isRefetching}
      labels={toolbarLabels}
    />
  )

  return (
    <Card withBorder padding="lg" radius="md">
      <Stack gap="sm">
        <Stack gap={2}>
          <Title order={4}>{t('translations.missing.title')}</Title>
          <Text size="sm" c={slate[5]}>
            {t('translations.missing.subtitle')}
          </Text>
        </Stack>
        {items.length >= MISSING_LOG_LIMIT && (
          <Text size="sm" c={slate[5]} data-testid="missing-latest-only">
            {t('translations.missing.latestOnly', { limit: MISSING_LOG_LIMIT })}
          </Text>
        )}
        <DataGrid<MissingTranslationRead>
          ariaLabel={t('translations.missing.gridLabel')}
          columns={columns}
          rows={rows}
          getRowId={(item) => `${item.language}:${item.key}`}
          sort={sort}
          onSortChange={setSort}
          density={density}
          loading={missing.isPending}
          fetchingNextPage={false}
          hasNextPage={false}
          onLoadMore={() => {}}
          total={rows.length}
          totalIsEstimate={false}
          isFiltered={predicates.length > 0}
          error={missing.isError ? apiRefusalText(t, missing.error, 'translations.loadError') : null}
          onRetry={() => void missing.refetch()}
          labels={{ ...labels, sortedBy }}
          toolbar={toolbar}
          headingFilters={{
            columnIds: new Set(filterFields.map((f) => f.id)),
            filteredIds: new Set(predicates.map((p) => p.fieldId)),
            renderEditor: (columnId, onClose) => renderEditor(columnId, { onClose }),
            labels: headingFilterLabels,
          }}
          emptyState={{ icon: null, title: t('translations.missing.empty'), description: '' }}
          emptyFilteredState={{ icon: null, title: t('translations.missing.emptyFiltered'), description: '' }}
          columnLayout={columnLayout}
          onColumnLayoutChange={gridPrefs.setColumnLayout}
        />
      </Stack>
    </Card>
  )
}
