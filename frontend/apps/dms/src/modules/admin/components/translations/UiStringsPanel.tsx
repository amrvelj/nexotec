import { useEffect, useMemo, useState } from 'react'
import { Alert, Badge, Card, Group, Stack, Text } from '@mantine/core'
import { useDebouncedValue } from '@mantine/hooks'
import { useInfiniteQuery, useQuery, useQueryClient } from '@tanstack/react-query'
import { Eye, Pencil } from 'lucide-react'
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
  slate,
  sortRowsInBrowser,
  type GridColumnDef,
  type RowMenuGroups,
} from '@nexotec/ui-kit'
import { api } from '../../../../api/client'
import type { UiTranslationKeyPage, UiTranslationKeyRead, UiTranslationNamespaces, UiTranslationRead } from '../../../../api/types'
import { useCanWrite } from '../../../../auth/useCanWrite'
import { SUPPORTED_LANGUAGES, toSwissLocale, type SupportedLanguage } from '../../../../i18n'
import { reloadPublishedTranslations } from '../../../../i18n/runtimeTranslations'
import { useDataGridLabels } from '../../../../shared/grid/useDataGridLabels'
import { useGridToolbarLabels } from '../../../../shared/grid/useGridToolbarLabels'
import { useFilterEditorLabels } from '../../../../shared/grid/useFilterEditorLabels'
import { useGridFilterPanelLabels, useGridSortedByLabel, useHeadingFilterLabels } from '../../../../shared/grid/useGridFilterLabels'
import { useFilterConditionLabels } from '../../../../shared/grid/useFilterConditionLabels'
import { useSavedViews } from '../../../../shared/grid/useSavedViews'
import { parseFiltersParam } from '../../../../shared/grid/filtersParam'
import { useGridPreferences } from '../../../../shared/grid/useGridPreferences'
import { useIdempotencyKey } from '../../../../shared/useIdempotencyKey'
import { useSortInUrl } from '../../../../shared/grid/useSortInUrl'
import { useUiPreferencesContext } from '../../../../shared/UiPreferencesContext'
import { apiRefusalText } from '../../../../shared/apiRefusal'
import { columnRegistryOf } from '../../../../shared/grid/columnRegistry'
import { formatDateTime } from '../../../../shared/format'
import { FourLanguageEditor, type EditorLanguageRow, type PublishOutcome } from './FourLanguageEditor'
import { buildUiStringFilterFields, filterUiStrings, keyPath, lastChanged, serverNarrowing } from './uiStringFilters'
import { MissingTranslationsCard } from './MissingTranslationsCard'
import { useSearchParamsPatch } from '../../../../shared/useSearchParamsPatch'

// The endpoint's largest page (`pagination_max_limit`): the grid loads the
// next one as the reader scrolls near the end, and a sort loads them all.
const PAGE_SIZE = 100
const BASE = '/platform/ui-translations'
const GRID_KEY = 'platform.translations.uiStrings'

function editorRows(item: UiTranslationKeyRead): Partial<Record<SupportedLanguage, EditorLanguageRow>> {
  const rows: Partial<Record<SupportedLanguage, EditorLanguageRow>> = {}
  for (const language of SUPPORTED_LANGUAGES) {
    const row = item[language]
    if (row) rows[language] = { value: row.value, seedValue: row.seedValue, edited: row.source === 'platform', version: row.version }
  }
  return rows
}

function rowPath(row: { namespace: string; key: string; language: string }): string {
  return `${BASE}/${encodeURIComponent(row.namespace)}/${encodeURIComponent(row.key)}/${row.language}`
}

/**
 * KAN-209 — the UI-strings source of the Translations panel (FR-A-30…32):
 * namespace/key search over every key the bundles shipped, the four-column
 * editor, the diff against the shipped text, publish and revert. Every write
 * is platform staff's at the API; anyone else reads (KAN-430: the actions
 * are hidden, never the data). The search, the filters, the sort and the
 * open key live in the URL (ADR-056).
 *
 * KAN-516 (Anto, 2026-11-13, option C): the keys are the kit's grid — the row
 * menu opens a key (ADR-061), the column choice is the user's (ADR-060), the
 * next page loads as the reader scrolls. The endpoint takes no sort, so the
 * grid sorts in the browser — and a sort orders the whole result, never the
 * part loaded so far: while one is set, the remaining pages are loaded too
 * (the search narrows them; the whole catalogue is some 3'000 keys). No sort
 * keeps the endpoint's order (area, then key).
 *
 * KAN-1207 (UIR-04): on the toolbar line — «Alle» and the user's own views,
 * the search, «Filter» (every column, and «Bearbeitet», which the old switch
 * held), «Ansicht» (row height, columns) and refresh. A filter orders nothing
 * the server has not sent: while one is set the remaining pages load too, as
 * for a sort, and the browser narrows the whole result (ADR-430).
 */
export function UiStringsPanel() {
  const { t, i18n } = useTranslation()
  const locale = toSwissLocale((SUPPORTED_LANGUAGES as readonly string[]).includes(i18n.language) ? (i18n.language as SupportedLanguage) : 'de')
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
  const [sort, setSort] = useSortInUrl(gridPrefs)
  const canWrite = useCanWrite('ui_translations')
  const queryClient = useQueryClient()
  const revertKey = useIdempotencyKey()
  const [searchParams, patchSearchParams] = useSearchParamsPatch()
  const openKey = searchParams.get('key')
  const [query, setQuery] = useState(searchParams.get('q') ?? '')
  const [debouncedQuery] = useDebouncedValue(query.trim(), 250)

  const updateUrl = (patch: Record<string, string | null>) => {
    // An empty value removes the parameter, as before KAN-1110 moved the write onto the patch hook.
    patchSearchParams(Object.fromEntries(Object.entries(patch).map(([key, value]) => [key, value === '' ? null : value])))
  }

  useEffect(() => {
    if ((searchParams.get('q') ?? '') !== debouncedQuery) updateUrl({ q: debouncedQuery || null })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [debouncedQuery])

  const namespaces = useQuery({
    queryKey: ['ui-translations', 'namespaces'],
    queryFn: () => api.get<UiTranslationNamespaces>(`${BASE}/namespaces`),
  })
  const filterFields = useMemo(() => buildUiStringFilterFields(t, namespaces.data?.items ?? []), [t, namespaces.data])
  const filtersParam = searchParams.get('filters')
  // A predicate from the URL or a saved view that this grid does not apply is neither applied nor shown (ADR-102).
  // An area filter from the URL applies at once; its choices fill in when the areas are read.
  const predicates = useMemo(() => offeredPredicates(parseFiltersParam(filtersParam), filterFields), [filtersParam, filterFields])
  const setPredicates = (next: FilterPredicate[]) => patchSearchParams({ filters: next.length > 0 ? JSON.stringify(next) : null, key: null })
  /** A field's one filter (ADR-102) replaced, or dropped with `null`: the view is now the user's own. */
  const setFieldFilter = (fieldId: string, next: FilterPredicate | null) => {
    setPredicates([...predicates.filter((p) => p.fieldId !== fieldId), ...(next ? [next] : [])])
    setAppliedViewId(null)
  }
  const { namespace, edited: editedOnly } = serverNarrowing(predicates, debouncedQuery !== '')

  const listKey = ['ui-translations', debouncedQuery, namespace, editedOnly] as const
  const list = useInfiniteQuery({
    queryKey: listKey,
    initialPageParam: null as string | null,
    queryFn: ({ pageParam }) => {
      const params = new URLSearchParams({ limit: String(PAGE_SIZE) })
      if (debouncedQuery) params.set('q', debouncedQuery)
      if (namespace) params.set('namespace', namespace)
      if (editedOnly) params.set('edited', 'true')
      if (pageParam) params.set('cursor', pageParam)
      return api.get<UiTranslationKeyPage>(`${BASE}?${params}`)
    },
    getNextPageParam: (last) => last.nextCursor ?? null,
  })
  // «Alle» counts what the search leaves of the catalogue. Unfiltered, that is the list's own first page; filtered,
  // one row read with the search alone tells it (the list's reads are narrowed by the area or «bearbeitet»).
  const allTotal = useQuery({
    queryKey: ['ui-translations', 'total', debouncedQuery] as const,
    queryFn: () => api.get<UiTranslationKeyPage>(`${BASE}?${new URLSearchParams({ limit: '1', ...(debouncedQuery ? { q: debouncedQuery } : {}) })}`),
    enabled: predicates.length > 0,
  })

  const items = useMemo(() => list.data?.pages.flatMap((page) => page.items) ?? [], [list.data])
  const firstPage = list.data?.pages[0]
  const selected = useMemo(() => items.find((item) => keyPath(item) === openKey) ?? null, [items, openKey])
  const rows = useMemo(() => (selected ? editorRows(selected) : {}), [selected])

  const columns: GridColumnDef<UiTranslationKeyRead>[] = useMemo(
    () => [
      {
        id: 'key',
        header: t('translations.columns.key'),
        cell: ({ row }) => keyPath(row.original),
        meta: { locked: true, mono: true, sortField: 'key', sortValue: keyPath },
      },
      {
        id: 'namespace',
        header: t('translations.columns.namespace'),
        cell: ({ row }) => row.original.namespace,
        meta: { mono: true, defaultVisible: false, sortField: 'namespace', sortValue: (item) => item.namespace },
      },
      ...SUPPORTED_LANGUAGES.map(
        (language): GridColumnDef<UiTranslationKeyRead> => ({
          id: language,
          header: t(`translations.languages.${language}`),
          cell: ({ row }) => {
            const value = row.original[language]
            return value ? (
              <Group gap={6} wrap="nowrap">
                <Text span size="sm" truncate>
                  {value.value}
                </Text>
                {value.source === 'platform' && (
                  <Badge size="xs" variant="light" color="grape" style={{ flexShrink: 0 }}>
                    {t('translations.status.platform')}
                  </Badge>
                )}
              </Group>
            ) : (
              <Text span size="sm" c={slate[4]} fs="italic">
                {t('translations.status.absent')}
              </Text>
            )
          },
          meta: { sortField: language, sortValue: (item) => item[language]?.value },
        }),
      ),
      {
        id: 'updatedAt',
        header: t('translations.columns.updatedAt'),
        cell: ({ row }) => {
          const stamp = lastChanged(row.original)
          return stamp ? formatDateTime(stamp, locale) : '—'
        },
        meta: { align: 'right', defaultVisible: false, sortField: 'updatedAt', sortValue: lastChanged },
      },
    ],
    [t, locale],
  )
  const columnRegistry = useMemo(() => columnRegistryOf(columns), [columns])
  const columnLayout = useMemo(() => gridPrefs.columnLayout ?? defaultColumnLayout(columnRegistry), [gridPrefs.columnLayout, columnRegistry])
  const filtered = useMemo(() => filterUiStrings(items, predicates, filterFields, locale), [items, predicates, filterFields, locale])
  const gridRows = useMemo(() => sortRowsInBrowser(filtered, sort, columns, locale), [filtered, sort, columns, locale])

  // A sort or a filter works on the whole result (ADR-430): while one is set, load what is left.
  const wholeResult = sort.length > 0 || predicates.length > 0
  const { hasNextPage, isFetchingNextPage, fetchNextPage } = list
  useEffect(() => {
    if (wholeResult && hasNextPage && !isFetchingNextPage) void fetchNextPage()
  }, [wholeResult, hasNextPage, isFetchingNextPage, fetchNextPage])

  // ADR-061: the one definition of what can be done to a key from the list.
  const rowMenu = (item: UiTranslationKeyRead): RowMenuGroups => ({
    edit: [
      canWrite
        ? { label: t('translations.open'), icon: <Pencil size={16} />, onClick: () => updateUrl({ key: keyPath(item) }), shortcut: 'edit' as const }
        : { label: t('translations.view'), icon: <Eye size={16} />, onClick: () => updateUrl({ key: keyPath(item) }) },
    ],
  })

  // A published or reverted row replaces its copy in every cached page.
  const replaceRow = (updated: UiTranslationRead) => {
    queryClient.setQueriesData<{ pages: UiTranslationKeyPage[]; pageParams: unknown[] }>({ queryKey: ['ui-translations'] }, (data) =>
      data && 'pages' in data
        ? {
            ...data,
            pages: data.pages.map((page) => ({
              ...page,
              items: page.items.map((item) =>
                item.namespace === updated.namespace && item.key === updated.key ? { ...item, [updated.language]: updated } : item,
              ),
            })),
          }
        : data,
    )
  }

  const afterWrite = async () => {
    await reloadPublishedTranslations()
    void queryClient.invalidateQueries({ queryKey: ['ui-translations'], refetchType: 'none' })
  }

  const publish = async (changes: { language: SupportedLanguage; value: string; version: number }[]): Promise<PublishOutcome[]> => {
    if (!selected) return []
    const outcomes: PublishOutcome[] = []
    for (const change of changes) {
      try {
        const updated = await api.put<UiTranslationRead>(
          rowPath({ ...selected, language: change.language }),
          { value: change.value },
          { 'If-Match': String(change.version) },
        )
        replaceRow(updated)
        outcomes.push({ language: change.language, error: null })
      } catch (err) {
        outcomes.push({ language: change.language, error: apiRefusalText(t, err, 'translations.loadError') })
      }
    }
    if (outcomes.some((o) => !o.error)) await afterWrite()
    return outcomes
  }

  const revert = async (language: SupportedLanguage, version: number): Promise<string | null> => {
    if (!selected) return null
    const path = `${rowPath({ ...selected, language })}/revert`
    try {
      const updated = await api.post<UiTranslationRead>(path, undefined, {
        'If-Match': String(version),
        ...revertKey.headers({ path, version }),
      })
      revertKey.renew()
      replaceRow(updated)
      await afterWrite()
      return null
    } catch (err) {
      return apiRefusalText(t, err, 'translations.loadError')
    }
  }

  const nothingImported = firstPage && firstPage.total === 0 && !debouncedQuery && predicates.length === 0

  // The toolbar line (ADR-377 (1)): one standard view, «Alle», with the catalogue's count; the user's own views
  // follow (KAN-1284), one the grid narrowed no tab's (ADR-102).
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
  // «Alle» counts the catalogue the search leaves; a filter narrows the grid, not the tab (as on the other lists).
  const allCount = firstPage && predicates.length === 0 ? firstPage.total : (allTotal.data?.total ?? null)
  const toolbarViews: GridToolbarView[] = [
    { id: 'all', label: t('translations.views.all'), count: allCount, countIsEstimate: (predicates.length === 0 ? firstPage?.totalIsEstimate : allTotal.data?.totalIsEstimate) ?? false },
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
      search={{ value: query, onChange: setQuery, placeholder: t('translations.search.placeholder') }}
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
        void list.refetch()
        void namespaces.refetch()
        if (predicates.length > 0) void allTotal.refetch()
      }}
      refreshing={list.isRefetching}
      labels={toolbarLabels}
    />
  )

  return (
    <Stack gap="md">
      {selected && (
        <FourLanguageEditor
          title={keyPath(selected)}
          rows={rows}
          canWrite={canWrite}
          onPublish={publish}
          onRevert={revert}
          onClose={() => updateUrl({ key: null })}
        />
      )}

      <Card withBorder padding="lg" radius="md">
        <Stack gap="md">
          {nothingImported && (
            <Alert color="yellow" variant="light">
              {t('translations.noSeed')}
            </Alert>
          )}

          <DataGrid<UiTranslationKeyRead>
            ariaLabel={t('translations.gridLabel')}
            columns={columns}
            rows={gridRows}
            getRowId={keyPath}
            sort={sort}
            onSortChange={setSort}
            density={density}
            // Filtered and still reading pages with nothing kept yet: loading, never «nothing matches» (ADR-430).
            loading={list.isPending || (predicates.length > 0 && Boolean(hasNextPage) && gridRows.length === 0 && !list.isError)}
            refetching={wholeResult && hasNextPage}
            fetchingNextPage={isFetchingNextPage}
            hasNextPage={hasNextPage}
            onLoadMore={() => void fetchNextPage()}
            // Filtered, the count is the rows the browser kept — an estimate until every page is in.
            total={predicates.length > 0 ? gridRows.length : (firstPage?.total ?? null)}
            totalIsEstimate={predicates.length > 0 ? hasNextPage : (firstPage?.totalIsEstimate ?? false)}
            isFiltered={Boolean(debouncedQuery) || predicates.length > 0}
            error={list.isError ? apiRefusalText(t, list.error, 'translations.loadError') : null}
            onRetry={() => void list.refetch()}
            labels={{ ...labels, sortedBy }}
            toolbar={toolbar}
            headingFilters={{
              columnIds: new Set(filterFields.map((f) => f.id)),
              filteredIds: new Set(predicates.map((p) => p.fieldId)),
              renderEditor: (columnId, onClose) => renderEditor(columnId, { onClose }),
              labels: headingFilterLabels,
            }}
            // Nothing imported yet: the alert above says why, so the grid says nothing more.
            emptyState={{ icon: null, title: nothingImported ? '' : t('translations.empty'), description: '' }}
            emptyFilteredState={{ icon: null, title: t('translations.emptyFiltered'), description: '' }}
            rowActions={rowMenu}
            columnLayout={columnLayout}
            onColumnLayoutChange={gridPrefs.setColumnLayout}
          />
        </Stack>
      </Card>

      <MissingTranslationsCard />
    </Stack>
  )
}
