import { useMemo, useState } from 'react'
import { Alert, Group, Stack, Text, Title } from '@mantine/core'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Eye, Pencil } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import {
  Badge,
  DataGrid,
  FilterEditor,
  type FilterPredicate,
  GridFilterPanel,
  gridFilterChips,
  GridToolbar,
  type GridToolbarView,
  LanguageBadge,
  offeredPredicates,
  type SavedView,
  sortSpecToQueryParam,
  toggleColumnVisibility,
  defaultColumnLayout,
  sortRowsInBrowser,
  useSetBreadcrumb,
  type GridColumnDef,
  type RowMenuGroups,
  PrimaryActionButton,
} from '@nexotec/ui-kit'
import { api } from '../api/client'
import type { StandardTextCategory, StandardTextList, StandardTextRegistryRead } from '../api/types'
import { useAuth } from '../auth/AuthContext'
import { StandardTextEditor } from '../components/standardTexts/StandardTextEditor'
import { TEXT_LANGUAGES, effective, entryKind, entryTitle, groupTexts, seedChanged, type TextEntry } from '../components/standardTexts/standardTextModel'
import { buildStandardTextFilterFields, filterStandardTexts, languageCount, lastChanged } from '../components/standardTexts/standardTextFilters'
import { useDataGridLabels } from '../hooks/useDataGridLabels'
import { useGridToolbarLabels } from '../hooks/useGridToolbarLabels'
import { useFilterEditorLabels } from '../hooks/useFilterEditorLabels'
import { useGridFilterPanelLabels, useGridSortedByLabel, useHeadingFilterLabels } from '../hooks/useGridFilterLabels'
import { useViewsAndFiltersLabels } from '../hooks/useViewsAndFiltersLabels'
import { useSavedViews } from '../hooks/useSavedViews'
import { parseFiltersParam } from '../shared/filtersParam'
import { useGridPreferences } from '../hooks/useGridPreferences'
import { useSortInUrl } from '../hooks/useSortInUrl'
import { useUiPreferencesContext } from '../hooks/UiPreferencesContext'
import { SUPPORTED_LANGUAGES, toSwissLocale, type SupportedLanguage } from '../i18n'
import { TEXT_CATEGORY_VALUES } from '../userOptions'
import { columnRegistryOf } from '../utils/columnRegistry'
import { formatDateTime } from '../utils/format'
import { useSearchParamsPatch } from '../shared/useSearchParamsPatch'

const standardTextsKey = (dealershipId: string) => ['standard-texts', dealershipId]

const GRID_KEY = 'administration.standardTexts.list'

/**
 * Dealer Administration › Standard texts (KAN-208; PRD "Standard texts";
 * A-RULE-0: the one place a Betrieb's wording is configured). The library
 * by category — the seeded templates labelled «Vorlage — bitte prüfen»
 * (FR-A-08), the Betrieb's adaptations and its own texts — and one editor
 * with language tabs, the target's placeholders only and a preview on sample
 * data (FR-A-07). Any role reads; a category is written by the manager or by
 * a user holding its delegation (FR-A-28): the library says which
 * (`writableCategories`), and the editor offers no write beyond it — the
 * server's gate stays the authority. The category tab, the filters and the
 * sort live in the URL (ADR-056).
 *
 * KAN-516 (Anto, 2026-11-13, option C): the library is the kit's grid — the
 * row menu opens a text (ADR-061), the columns are the user's (ADR-060) —
 * and, being a short fixed list the endpoint does not sort, it sorts in the
 * browser (`sortRowsInBrowser`); no sort keeps the library's own order (use,
 * position, code). KAN-1207 (UIR-04): on the toolbar line — the categories
 * are its tabs, every column filters in the browser (ADR-338), «Ansicht»
 * holds the row height and the columns.
 */
export function StandardTextsPage() {
  const { t, i18n } = useTranslation()
  useSetBreadcrumb([t('shell.nav.administration'), t('standardTexts.title')])
  const { activeDealership } = useAuth()
  const dealershipId = activeDealership?.id ?? ''
  const queryClient = useQueryClient()
  const { density, setDensity } = useUiPreferencesContext()
  const labels = useDataGridLabels()
  const toolbarLabels = useGridToolbarLabels()
  const conditionLabels = useViewsAndFiltersLabels().filters
  const editorLabels = useFilterEditorLabels()
  const filterPanelLabels = useGridFilterPanelLabels()
  const headingFilterLabels = useHeadingFilterLabels()
  const sortedBy = useGridSortedByLabel()
  const savedViews = useSavedViews(GRID_KEY)
  const [appliedViewId, setAppliedViewId] = useState<string | null>(null)
  const gridPrefs = useGridPreferences(GRID_KEY, { sort: [] })
  const [sort, setSort] = useSortInUrl(gridPrefs)
  const [params, patchSearchParams] = useSearchParamsPatch()
  const isCategory = (value: string | null | undefined): value is StandardTextCategory => (TEXT_CATEGORY_VALUES as string[]).includes(value ?? '')
  const categoryParam = params.get('category')
  const category: StandardTextCategory = isCategory(categoryParam) ? categoryParam : 'document'
  const uiLanguage: SupportedLanguage = (SUPPORTED_LANGUAGES as readonly string[]).includes(i18n.language)
    ? (i18n.language as SupportedLanguage)
    : 'de'
  const locale = toSwissLocale(uiLanguage)
  const [editing, setEditing] = useState<{ code: string | null } | null>(null)

  const library = useQuery({
    queryKey: standardTextsKey(dealershipId),
    queryFn: () => api.get<StandardTextList>(`/dealerships/${dealershipId}/standard-texts`),
    enabled: dealershipId !== '',
  })
  const registry = useQuery({
    queryKey: ['standard-text-registry'],
    queryFn: () => api.get<StandardTextRegistryRead>('/standard-text-registry'),
    staleTime: Infinity,
  })

  const entries = useMemo(() => groupTexts(library.data?.items ?? []), [library.data])
  const writable = new Set(library.data?.writableCategories ?? [])
  const categoryWritable = writable.has(category)
  const targets = (registry.data?.targets ?? []).filter((target) => target.category === category)
  const inCategory = useMemo(() => entries.filter((entry) => entry.category === category), [entries, category])
  const editingEntry = editing?.code ? (entries.find((entry) => entry.code === editing.code) ?? null) : null

  const countOf = (value: StandardTextCategory) => entries.filter((entry) => entry.category === value).length

  // KAN-1207 (UIR-04): every column filters, in the browser as the library sorts (ADR-338); the filters are in the URL.
  const filterFields = useMemo(() => buildStandardTextFilterFields(t), [t])
  const filtersParam = params.get('filters')
  // A predicate from the URL or a saved view that this grid does not apply is neither applied nor shown (ADR-102).
  const predicates = useMemo(() => offeredPredicates(parseFiltersParam(filtersParam), filterFields), [filtersParam, filterFields])
  const setPredicates = (next: FilterPredicate[]) => patchSearchParams({ filters: next.length > 0 ? JSON.stringify(next) : null })
  /** A field's one filter (ADR-102) replaced, or dropped with `null`: the view is now the user's own. */
  const setFieldFilter = (fieldId: string, next: FilterPredicate | null) => {
    setPredicates([...predicates.filter((p) => p.fieldId !== fieldId), ...(next ? [next] : [])])
    setAppliedViewId(null)
  }
  const filtered = useMemo(
    () => filterStandardTexts(inCategory, predicates, filterFields, uiLanguage, locale),
    [inCategory, predicates, filterFields, uiLanguage, locale],
  )

  const columns: GridColumnDef<TextEntry>[] = useMemo(
    () => [
      {
        id: 'title',
        header: t('standardTexts.columns.title'),
        cell: ({ row }) => entryTitle(row.original, uiLanguage),
        meta: {
          locked: true,
          sortField: 'title',
          sortValue: (entry) => entryTitle(entry, uiLanguage),
          secondary: (entry) => (effective(entry, uiLanguage)?.active === false ? t('standardTexts.inactive') : null),
        },
      },
      {
        id: 'code',
        header: t('standardTexts.columns.code'),
        cell: ({ row }) => row.original.code,
        meta: { mono: true, defaultVisible: false, sortField: 'code', sortValue: (entry) => entry.code },
      },
      {
        id: 'appliesTo',
        header: t('standardTexts.columns.appliesTo'),
        cell: ({ row }) => t(`standardTexts.appliesTo.${row.original.appliesTo}`),
        meta: { sortField: 'appliesTo', sortValue: (entry) => t(`standardTexts.appliesTo.${entry.appliesTo}`) },
      },
      {
        id: 'slot',
        header: t('standardTexts.columns.slot'),
        cell: ({ row }) => t(`standardTexts.slot.${row.original.slot}`),
        meta: { sortField: 'slot', sortValue: (entry) => t(`standardTexts.slot.${entry.slot}`) },
      },
      {
        id: 'source',
        header: t('standardTexts.columns.source'),
        cell: ({ row }) => {
          const kind = entryKind(row.original)
          return (
            <Group gap={6} wrap="nowrap">
              <Badge tone={kind === 'template' ? 'warning' : kind === 'adapted' ? 'purple' : 'slate'}>{t(`standardTexts.badge.${kind}`)}</Badge>
              {seedChanged(row.original) && (
                <Badge tone="destructive" dot>
                  {t('standardTexts.badge.seedChanged')}
                </Badge>
              )}
            </Group>
          )
        },
        meta: { sortField: 'source', sortValue: (entry) => t(`standardTexts.badge.${entryKind(entry)}`) },
      },
      {
        id: 'languages',
        header: t('standardTexts.columns.languages'),
        cell: ({ row }) => (
          <Group gap={6} wrap="nowrap">
            {TEXT_LANGUAGES.filter((language) => effective(row.original, language) !== null).map((language) => (
              <LanguageBadge key={language} language={language} />
            ))}
          </Group>
        ),
        meta: {
          sortField: 'languages',
          sortValue: languageCount,
        },
      },
      {
        id: 'default',
        header: t('standardTexts.columns.default'),
        cell: ({ row }) => (effective(row.original, uiLanguage)?.isDefault ? t('common.yes') : '—'),
        meta: { sortField: 'default', sortValue: (entry) => effective(entry, uiLanguage)?.isDefault === true },
      },
      {
        id: 'updatedAt',
        header: t('standardTexts.columns.updatedAt'),
        cell: ({ row }) => {
          const stamp = lastChanged(row.original)
          return stamp ? formatDateTime(stamp, locale) : '—'
        },
        meta: { align: 'right', defaultVisible: false, sortField: 'updatedAt', sortValue: lastChanged },
      },
    ],
    [t, uiLanguage, locale],
  )
  const columnRegistry = useMemo(() => columnRegistryOf(columns), [columns])
  const columnLayout = useMemo(() => gridPrefs.columnLayout ?? defaultColumnLayout(columnRegistry), [gridPrefs.columnLayout, columnRegistry])
  const rows = useMemo(() => sortRowsInBrowser(filtered, sort, columns, locale), [filtered, sort, columns, locale])

  // ADR-061: the one definition of what can be done to a text from the list.
  const rowMenu = (entry: TextEntry): RowMenuGroups => ({
    edit: [
      categoryWritable
        ? { label: t('standardTexts.edit'), icon: <Pencil size={16} />, onClick: () => setEditing({ code: entry.code }), shortcut: 'edit' as const }
        : { label: t('standardTexts.view'), icon: <Eye size={16} />, onClick: () => setEditing({ code: entry.code }) },
    ],
  })

  // The toolbar line (ADR-377 (1)): the six categories are the tabs, one for one with the tabs the library had, each
  // counting its texts; the user's own views follow (KAN-1284). An own view opens the category it was saved on
  // (`scope`, ADR-416), with its sort and filters in one write; one the grid narrowed is no tab's (ADR-102).
  const applyOwnView = (own: SavedView) => {
    setAppliedViewId(own.id)
    if (own.snapshot.sort) gridPrefs.setSort(own.snapshot.sort)
    if (own.snapshot.columnLayout) gridPrefs.setColumnLayout(own.snapshot.columnLayout)
    patchSearchParams({
      category: isCategory(own.snapshot.scope) ? own.snapshot.scope : null,
      sort: own.snapshot.sort ? (sortSpecToQueryParam(own.snapshot.sort) ?? null) : null,
      filters: own.snapshot.filters && own.snapshot.filters.length > 0 ? JSON.stringify(own.snapshot.filters) : null,
    })
  }
  const appliedView = savedViews.views.find((v) => v.id === appliedViewId)
  const ownViewId =
    appliedView &&
    (appliedView.snapshot.scope === undefined || isCategory(appliedView.snapshot.scope)) &&
    offeredPredicates(appliedView.snapshot.filters ?? [], filterFields).length === (appliedView.snapshot.filters ?? []).length
      ? appliedView.id
      : null
  const toolbarViews: GridToolbarView[] = [
    ...TEXT_CATEGORY_VALUES.map((value) => ({ id: value, label: t(`standardTexts.category.${value}`), count: library.data ? countOf(value) : null })),
    ...savedViews.views.map((own) => ({ id: own.id, label: own.name, own: true, isDefault: own.isDefault })),
  ]
  const selectView = (id: string) => {
    if (isCategory(id)) {
      setAppliedViewId(null)
      patchSearchParams({ category: id === 'document' ? null : id })
      return
    }
    const own = savedViews.views.find((v) => v.id === id)
    if (own) applyOwnView(own)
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
      activeViewId={appliedViewId ? ownViewId : category}
      onSelectView={selectView}
      ownViews={{
        // The category it is saved on is part of the view: opened again, it shows these texts (KAN-1181).
        onSave: (name) =>
          setAppliedViewId(
            savedViews.saveView(name, {
              sort,
              columnLayout: gridPrefs.columnLayout ?? undefined,
              filters: predicates,
              ...(category === 'document' ? {} : { scope: category }),
            }),
          ),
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
      onRefresh={() => void library.refetch()}
      refreshing={library.isRefetching}
      labels={toolbarLabels}
    />
  )

  return (
    <Stack gap="md">
      <Group justify="space-between" align="flex-start">
        <div>
          <Title order={2}>{t('standardTexts.title')}</Title>
          <Text c="dimmed" fz="sm">
            {t('standardTexts.subtitle')}
          </Text>
        </div>
        {categoryWritable && targets.length > 0 && <PrimaryActionButton onClick={() => setEditing({ code: null })}>{t('standardTexts.newText')}</PrimaryActionButton>}
      </Group>
      <Alert color="yellow" variant="light">
        {t('standardTexts.disclaimer')}
      </Alert>

      {/* A failed library read is the grid's own error line, with its retry; this alert is the registry's. */}
      {registry.isError && (
        <Alert color="red" role="alert">
          {t('standardTexts.loadError')}
        </Alert>
      )}
      {library.data && !categoryWritable && (
        <Text c="dimmed" fz="sm">
          {t('standardTexts.readOnly')}
        </Text>
      )}
      {/* Drawn in every state, so the tab line and refresh stay while loading and after a failed read. */}
      <DataGrid<TextEntry>
        ariaLabel={t(`standardTexts.category.${category}`)}
        columns={columns}
        rows={rows}
        getRowId={(entry) => entry.code}
        sort={sort}
        onSortChange={setSort}
        density={density}
        // Nothing shown yet: the read is pending, or waits for the signed-in Betrieb (`enabled`), never the empty state.
        loading={!library.data && !library.isError}
        error={library.isError ? t('standardTexts.loadError') : null}
        onRetry={() => void library.refetch()}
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
        emptyState={{ icon: null, title: t('standardTexts.empty'), description: '' }}
        emptyFilteredState={{ icon: null, title: t('standardTexts.emptyFiltered'), description: '' }}
        rowActions={rowMenu}
        columnLayout={columnLayout}
        onColumnLayoutChange={gridPrefs.setColumnLayout}
      />

      {editing && registry.data && (
        <StandardTextEditor
          key={editing.code ?? 'new'}
          opened
          onClose={() => setEditing(null)}
          dealershipId={dealershipId}
          category={category}
          entry={editingEntry}
          targets={targets}
          writable={categoryWritable}
          uiLanguage={uiLanguage}
          onSaved={() => void queryClient.invalidateQueries({ queryKey: standardTextsKey(dealershipId) })}
        />
      )}
    </Stack>
  )
}
