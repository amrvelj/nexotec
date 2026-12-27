import { useEffect, useMemo, useState } from 'react'
import { Alert, Badge, Card, Group, Stack, Text } from '@mantine/core'
import { useDebouncedValue } from '@mantine/hooks'
import { useQuery, useQueryClient } from '@tanstack/react-query'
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
import type { StandardTextSeedGroup, StandardTextSeedList, StandardTextSeedRead } from '../../../../api/types'
import { useCanWrite } from '../../../../auth/useCanWrite'
import { SUPPORTED_LANGUAGES, toSwissLocale, type SupportedLanguage } from '../../../../i18n'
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
import { buildStandardTextSeedFilterFields, filterStandardTextSeeds, seedLastChanged as lastChanged, seedTarget } from './standardTextSeedFilters'
import { useSearchParamsPatch } from '../../../../shared/useSearchParamsPatch'

const BASE = '/platform/standard-text-seeds'
const GRID_KEY = 'platform.translations.standardTextSeeds'

type Field = 'title' | 'body'

function editorRows(group: StandardTextSeedGroup, field: Field): Partial<Record<SupportedLanguage, EditorLanguageRow>> {
  const rows: Partial<Record<SupportedLanguage, EditorLanguageRow>> = {}
  for (const language of SUPPORTED_LANGUAGES) {
    const row = group[language]
    if (!row) continue
    const value = field === 'title' ? row.title : row.body
    const shipped = field === 'title' ? row.shippedTitle : row.shippedBody
    // A seed the release does not ship has nothing to diff against: its own text.
    const seedValue = shipped ?? value
    rows[language] = { value, seedValue, edited: value !== seedValue, version: row.version }
  }
  return rows
}

/**
 * KAN-209 on KAN-208's library — the standard-text seeds source of the
 * Translations panel (D-A-23, FR-A-29): the texts Nexotec ships to every
 * Betrieb, one row per code, title and body each in the four-column editor
 * with the diff against the shipped wording, publish and revert. A seed edit
 * never touches a Betrieb's adaptation; the Betrieb's row is flagged "the
 * standard text has changed". Platform staff write at the API
 * (`ui_translations`, the matrix row "UI translations and seed library");
 * anyone else reads. The search, the filters, the sort and the open code
 * are in the URL.
 *
 * KAN-516 (Anto, 2026-11-13, option C): the library is the kit's grid — the
 * row menu opens a seed (ADR-061), the column choice is the user's (ADR-060)
 * — and, a short fixed list the endpoint does not sort, it sorts in the
 * browser. No sort keeps the endpoint's order.
 *
 * KAN-1207 (UIR-04): on the toolbar line — «Alle» and the user's own views,
 * the search, «Filter» (every column, the category the old picker held, all
 * applied in the browser as the list sorts, ADR-338), «Ansicht» and refresh.
 */
export function StandardTextSeedsPanel() {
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
  const openCode = searchParams.get('code')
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

  // The library is read whole (the search narrows it on the server); every filter is applied in the browser.
  const listKey = ['standard-text-seeds', debouncedQuery] as const
  const list = useQuery({
    queryKey: listKey,
    queryFn: () => api.get<StandardTextSeedList>(debouncedQuery ? `${BASE}?${new URLSearchParams({ q: debouncedQuery })}` : BASE),
  })
  const items = useMemo(() => list.data?.items ?? [], [list.data])
  const filterFields = useMemo(() => buildStandardTextSeedFilterFields(t), [t])
  const filtersParam = searchParams.get('filters')
  // A predicate from the URL or a saved view that this grid does not apply is neither applied nor shown (ADR-102).
  const predicates = useMemo(() => offeredPredicates(parseFiltersParam(filtersParam), filterFields), [filtersParam, filterFields])
  const setPredicates = (next: FilterPredicate[]) => patchSearchParams({ filters: next.length > 0 ? JSON.stringify(next) : null, code: null })
  /** A field's one filter (ADR-102) replaced, or dropped with `null`: the view is now the user's own. */
  const setFieldFilter = (fieldId: string, next: FilterPredicate | null) => {
    setPredicates([...predicates.filter((p) => p.fieldId !== fieldId), ...(next ? [next] : [])])
    setAppliedViewId(null)
  }
  const filtered = useMemo(() => filterStandardTextSeeds(items, predicates, filterFields, t, locale), [items, predicates, filterFields, t, locale])
  const selected = useMemo(() => items.find((group) => group.code === openCode) ?? null, [items, openCode])
  const titleRows = useMemo(() => (selected ? editorRows(selected, 'title') : {}), [selected])
  const bodyRows = useMemo(() => (selected ? editorRows(selected, 'body') : {}), [selected])

  const columns: GridColumnDef<StandardTextSeedGroup>[] = useMemo(() => {
    const target = (group: StandardTextSeedGroup) => seedTarget(t, group)
    return [
      {
        id: 'code',
        header: t('translations.seeds.columns.code'),
        cell: ({ row }) => row.original.code,
        meta: { locked: true, mono: true, sortField: 'code', sortValue: (group) => group.code },
      },
      {
        id: 'target',
        header: t('translations.seeds.columns.target'),
        cell: ({ row }) => target(row.original),
        meta: { sortField: 'target', sortValue: target },
      },
      {
        id: 'category',
        header: t('translations.seeds.columns.category'),
        cell: ({ row }) => t(`standardTexts.category.${row.original.category}`),
        meta: { defaultVisible: false, sortField: 'category', sortValue: (group) => t(`standardTexts.category.${group.category}`) },
      },
      {
        id: 'appliesTo',
        header: t('translations.seeds.columns.appliesTo'),
        cell: ({ row }) => t(`standardTexts.appliesTo.${row.original.appliesTo}`),
        meta: { defaultVisible: false, sortField: 'appliesTo', sortValue: (group) => t(`standardTexts.appliesTo.${group.appliesTo}`) },
      },
      {
        id: 'slot',
        header: t('translations.seeds.columns.slot'),
        cell: ({ row }) => t(`standardTexts.slot.${row.original.slot}`),
        meta: { defaultVisible: false, sortField: 'slot', sortValue: (group) => t(`standardTexts.slot.${group.slot}`) },
      },
      ...SUPPORTED_LANGUAGES.map(
        (language): GridColumnDef<StandardTextSeedGroup> => ({
          id: language,
          header: t(`translations.languages.${language}`),
          cell: ({ row }) => {
            const seed = row.original[language]
            return seed ? (
              <Group gap={6} wrap="nowrap">
                <Text span size="sm" truncate>
                  {seed.title}
                </Text>
                {seed.edited && (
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
          meta: { sortField: language, sortValue: (group) => group[language]?.title },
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
    ]
  }, [t, locale])
  const columnRegistry = useMemo(() => columnRegistryOf(columns), [columns])
  const columnLayout = useMemo(() => gridPrefs.columnLayout ?? defaultColumnLayout(columnRegistry), [gridPrefs.columnLayout, columnRegistry])
  const gridRows = useMemo(() => sortRowsInBrowser(filtered, sort, columns, locale), [filtered, sort, columns, locale])

  // ADR-061: the one definition of what can be done to a seed from the list.
  const rowMenu = (group: StandardTextSeedGroup): RowMenuGroups => ({
    edit: [
      canWrite
        ? { label: t('translations.open'), icon: <Pencil size={16} />, onClick: () => updateUrl({ code: group.code }), shortcut: 'edit' as const }
        : { label: t('translations.view'), icon: <Eye size={16} />, onClick: () => updateUrl({ code: group.code }) },
    ],
  })

  // A written seed row replaces its copy in every cached listing.
  const replaceRow = (code: string, updated: StandardTextSeedRead) => {
    queryClient.setQueriesData<StandardTextSeedList>({ queryKey: ['standard-text-seeds'] }, (data) =>
      data
        ? { ...data, items: data.items.map((group) => (group.code === code ? { ...group, [updated.language]: updated } : group)) }
        : data,
    )
  }

  const publish =
    (field: Field) =>
    async (changes: { language: SupportedLanguage; value: string; version: number }[]): Promise<PublishOutcome[]> => {
      if (!selected) return []
      const outcomes: PublishOutcome[] = []
      for (const change of changes) {
        const row = selected[change.language]
        if (!row) continue
        try {
          const updated = await api.put<StandardTextSeedRead>(
            `${BASE}/${row.id}`,
            { [field]: change.value },
            { 'If-Match': String(change.version) },
          )
          replaceRow(selected.code, updated)
          outcomes.push({ language: change.language, error: null })
        } catch (err) {
          outcomes.push({ language: change.language, error: apiRefusalText(t, err, 'translations.seeds.loadError') })
        }
      }
      return outcomes
    }

  const revert = async (language: SupportedLanguage, version: number): Promise<string | null> => {
    const row = selected?.[language]
    if (!selected || !row) return null
    const path = `${BASE}/${row.id}/revert`
    try {
      const updated = await api.post<StandardTextSeedRead>(path, undefined, {
        'If-Match': String(version),
        ...revertKey.headers({ path, version }),
      })
      revertKey.renew()
      replaceRow(selected.code, updated)
      return null
    } catch (err) {
      return apiRefusalText(t, err, 'translations.seeds.loadError')
    }
  }

  // The toolbar line (ADR-377 (1)): one standard view, «Alle», with the templates the search leaves; the user's own
  // views follow (KAN-1284), one the grid narrowed no tab's (ADR-102).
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
    { id: 'all', label: t('translations.seeds.views.all'), count: list.data ? items.length : null },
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
      search={{ value: query, onChange: setQuery, placeholder: t('translations.seeds.search.placeholder') }}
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
      onRefresh={() => void list.refetch()}
      refreshing={list.isRefetching}
      labels={toolbarLabels}
    />
  )

  return (
    <Stack gap="md">
      <Text size="sm" c={slate[5]}>
        {t('translations.seeds.subtitle')}
      </Text>
      <Alert color="yellow" variant="light">
        {t('standardTexts.disclaimer')}
      </Alert>

      {selected && (
        <Stack gap="md">
          <FourLanguageEditor
            title={selected.code}
            headingLabel={t('translations.seeds.fieldTitle')}
            placeholderExample="{{document.date}}"
            rows={titleRows}
            canWrite={canWrite}
            onPublish={publish('title')}
            onRevert={revert}
            onClose={() => updateUrl({ code: null })}
          />
          <FourLanguageEditor
            title={selected.code}
            headingLabel={t('translations.seeds.fieldBody')}
            placeholderExample="{{document.date}}"
            rows={bodyRows}
            canWrite={canWrite}
            onPublish={publish('body')}
            onRevert={revert}
          />
        </Stack>
      )}

      <Card withBorder padding="lg" radius="md">
        <Stack gap="md">
          <DataGrid<StandardTextSeedGroup>
            ariaLabel={t('translations.seeds.gridLabel')}
            columns={columns}
            rows={gridRows}
            getRowId={(group) => group.code}
            sort={sort}
            onSortChange={setSort}
            density={density}
            loading={list.isPending}
            fetchingNextPage={false}
            hasNextPage={false}
            onLoadMore={() => {}}
            total={gridRows.length}
            totalIsEstimate={false}
            isFiltered={Boolean(debouncedQuery) || predicates.length > 0}
            error={list.isError ? apiRefusalText(t, list.error, 'translations.seeds.loadError') : null}
            onRetry={() => void list.refetch()}
            labels={{ ...labels, sortedBy }}
            toolbar={toolbar}
            headingFilters={{
              columnIds: new Set(filterFields.map((f) => f.id)),
              filteredIds: new Set(predicates.map((p) => p.fieldId)),
              renderEditor: (columnId, onClose) => renderEditor(columnId, { onClose }),
              labels: headingFilterLabels,
            }}
            emptyState={{ icon: null, title: t('translations.seeds.empty'), description: '' }}
            emptyFilteredState={{ icon: null, title: t('translations.seeds.emptyFiltered'), description: '' }}
            rowActions={rowMenu}
            columnLayout={columnLayout}
            onColumnLayoutChange={gridPrefs.setColumnLayout}
          />
        </Stack>
      </Card>
    </Stack>
  )
}
