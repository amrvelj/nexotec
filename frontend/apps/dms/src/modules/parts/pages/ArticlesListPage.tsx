import { useEffect, useMemo, useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { Button, Group, Stack, Text, Title } from '@mantine/core'
import { useDebouncedValue } from '@mantine/hooks'
import { useInfiniteQuery, useQuery, useQueryClient } from '@tanstack/react-query'
import { Cog, Plus } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import {
  ActionBar,
  Badge,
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
  ViewsAndFilters,
} from '@nexotec/ui-kit'
import { api } from '../../../api/client'
import type { GridSchemaRead, PartsArticlePage, PartsArticleSummary } from '../../../api/types'
import { useAuth } from '../../../auth/AuthContext'
import { useCanWrite } from '../../../auth/useCanWrite'
import { ArticleDialog } from '../components/ArticleDialog'
import { buildArticleRowMenu } from '../components/articleRowMenu'
import { useActionBarLabels } from '../../../hooks/useActionBarLabels'
import { useColumnPanelLabels } from '../../../hooks/useColumnPanelLabels'
import { useDataGridLabels } from '../../../hooks/useDataGridLabels'
import { useGridPreferences } from '../../../hooks/useGridPreferences'
import { useSavedViews } from '../../../hooks/useSavedViews'
import { useUiPreferencesContext } from '../../../hooks/UiPreferencesContext'
import { useViewsAndFiltersLabels } from '../../../hooks/useViewsAndFiltersLabels'
import { toSwissLocale, type SupportedLanguage } from '../../../i18n'
import { sortableFieldsOf } from '../../../shared/gridSchema'
import { formatDateTime, formatNumber } from '../../../utils/format'
import { ARTICLE_CHIPS, type ArticleChip, applyArticleFilters, articleHref, buildArticleFilterFields } from '../partsOptions'

const GRID_KEY = 'parts.articles'
const DEFAULT_SORT: SortSpec[] = [{ field: 'number', direction: 'asc' }]

function parseFiltersParam(raw: string): FilterPredicate[] {
  try {
    const parsed: unknown = JSON.parse(raw)
    return Array.isArray(parsed) ? (parsed as FilterPredicate[]) : []
  } catch {
    // A hand-edited or truncated URL opens with no filters rather than failing.
    return []
  }
}

/**
 * T2 — the articles (KAN-963; slice 2, section 3.1). Server-side search (decision 141), chips,
 * filters, sort and cursor paging over `GET …/parts/articles`, on the list-query layer (ADR-179):
 * the sortable headers, the filter fields and the default visibility are the served schema's
 * (`…/parts/articles/grid-schema`), a column's id is its schema field. Search, chip, filter and
 * sort live in the URL (ADR-056). Without count mode and without stock: «Bestand», «Reserviert»,
 * «Frei», «Unter Minimum», «Bestand prüfen», the stock value and the lists come with the shelf
 * (KAN-965, KAN-1007); «Neuer Artikel» with this ticket's next pull request. A row opens the article (T3).
 */
export function ArticlesListPage() {
  const { t, i18n } = useTranslation()
  const locale = toSwissLocale(i18n.language as SupportedLanguage)
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const canWrite = useCanWrite('parts_articles')
  const [createOpen, setCreateOpen] = useState(false)
  const { activeDealership, entitlements } = useAuth()
  // Starting shelf work is the module Parts' (ADR-258).
  const shelfModule = entitlements.includes('parts')
  const dealershipId = activeDealership?.id ?? ''
  const base = `/dealerships/${dealershipId}/parts/articles`
  const dataGridLabels = useDataGridLabels()
  const columnPanelLabels = useColumnPanelLabels()
  const viewsAndFiltersLabels = useViewsAndFiltersLabels()
  const actionBarLabels = useActionBarLabels()
  const { density, setDensity } = useUiPreferencesContext()
  const gridPrefs = useGridPreferences(GRID_KEY, { sort: DEFAULT_SORT })
  const savedViews = useSavedViews(GRID_KEY)
  const [searchParams, setSearchParams] = useSearchParams()
  const [appliedViewId, setAppliedViewId] = useState<string | null>(null)

  const { data: gridSchema, isError: schemaFailed, refetch: refetchSchema } = useQuery({
    queryKey: ['grid-schema', 'parts-articles', dealershipId],
    queryFn: () => api.get<GridSchemaRead>(`${base}/grid-schema`),
    staleTime: Infinity,
    enabled: dealershipId !== '',
  })
  const sortableFields = useMemo(() => sortableFieldsOf(gridSchema), [gridSchema])
  const sort = (searchParams.get('sort') ? sortSpecFromQueryParam(searchParams.get('sort')) : gridPrefs.sort).filter((s) =>
    sortableFields.has(s.field),
  )
  const urlPredicates = searchParams.get('filters') ? parseFiltersParam(searchParams.get('filters')!) : []
  const chipParam = searchParams.get('chip')
  const chip = chipParam && (ARTICLE_CHIPS as readonly string[]).includes(chipParam) ? (chipParam as ArticleChip) : null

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
      { replace: true },
    )
  }
  const setSort = (next: SortSpec[]) => {
    gridPrefs.setSort(next)
    updateUrl({ sort: sortSpecToQueryParam(next) ?? null })
  }
  const setPredicates = (next: FilterPredicate[]) => {
    updateUrl({ filters: next.length > 0 ? JSON.stringify(next) : null })
  }

  const [query, setQuery] = useState(() => searchParams.get('q') ?? '')
  const [debouncedQuery] = useDebouncedValue(query, 250)
  useEffect(() => {
    updateUrl({ q: debouncedQuery || null })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [debouncedQuery])

  const yesNo = (value: boolean) => (value ? t('common.yes') : t('common.no'))
  const columns: GridColumnDef<PartsArticleSummary>[] = useMemo(
    () => [
      {
        id: 'number',
        header: t('parts.articles.columns.number'),
        cell: ({ row }) => row.original.number,
        meta: { pinned: 'left', mono: true, locked: true },
      },
      {
        id: 'name',
        header: t('parts.articles.columns.name'),
        // The marks of T2 beside the name: «Listenpreis alt», «Neu, nicht geprüft», «Inaktiv».
        meta: { width: 360 },
        cell: ({ row }) => (
          <Group gap={6} wrap="nowrap">
            <Text fz="sm" fw={600} truncate>
              {row.original.name}
            </Text>
            {row.original.isListPriceOld && <Badge tone="warning">{t('parts.articles.marks.listPriceOld')}</Badge>}
            {row.original.isUnchecked && <Badge tone="informational">{t('parts.articles.marks.unchecked')}</Badge>}
            {!row.original.isActive && <Badge tone="slate">{t('parts.articles.marks.inactive')}</Badge>}
          </Group>
        ),
      },
      {
        id: 'articleGroupName',
        header: t('parts.articles.columns.articleGroup'),
        cell: ({ row }) => row.original.articleGroupName ?? '',
      },
      {
        id: 'kind',
        header: t('parts.articles.columns.kind'),
        cell: ({ row }) => (
          <Badge tone={row.original.kind === 'stock' ? 'success' : 'slate'} dot>
            {t(`parts.article.kind.${row.original.kind}`)}
          </Badge>
        ),
      },
      { id: 'unitName', header: t('parts.articles.columns.unit'), cell: ({ row }) => row.original.unitName ?? '' },
      { id: 'manufacturer', header: t('parts.articles.columns.manufacturer'), cell: ({ row }) => row.original.manufacturer ?? '' },
      {
        id: 'manufacturerNumber',
        header: t('parts.articles.columns.manufacturerNumber'),
        cell: ({ row }) => row.original.manufacturerNumber ?? '',
        meta: { mono: true },
      },
      { id: 'isActive', header: t('parts.articles.columns.isActive'), cell: ({ row }) => yesNo(row.original.isActive) },
      { id: 'isUnchecked', header: t('parts.articles.columns.isUnchecked'), cell: ({ row }) => yesNo(row.original.isUnchecked) },
      { id: 'inHouse', header: t('parts.articles.columns.inHouse'), cell: ({ row }) => yesNo(row.original.inHouse) },
      {
        id: 'purchaseUnitName',
        header: t('parts.articles.columns.purchaseUnitName'),
        cell: ({ row }) => row.original.purchaseUnitName ?? '',
      },
      {
        id: 'purchaseUnitContent',
        header: t('parts.articles.columns.purchaseUnitContent'),
        cell: ({ row }) => (row.original.purchaseUnitContent ? formatNumber(Number(row.original.purchaseUnitContent)) : ''),
        meta: { align: 'right' },
      },
      {
        // Decision 121, check 196: the old number's row names its successor.
        id: 'replacedByNumber',
        header: t('parts.articles.columns.replacedByNumber'),
        cell: ({ row }) => row.original.replacedByNumber ?? '',
        meta: { mono: true },
      },
      {
        id: 'createdAt',
        header: t('parts.articles.columns.createdAt'),
        cell: ({ row }) => formatDateTime(row.original.createdAt, locale),
        meta: { align: 'right' },
      },
      {
        id: 'updatedAt',
        header: t('parts.articles.columns.updatedAt'),
        cell: ({ row }) => formatDateTime(row.original.updatedAt, locale),
        meta: { align: 'right' },
      },
    ],
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [t, locale],
  )

  const filterFields = useMemo(() => buildArticleFilterFields(t, gridSchema), [t, gridSchema])
  const predicates = offeredPredicates(urlPredicates, filterFields)

  const defaultVisible = useMemo(() => new Map((gridSchema?.fields ?? []).map((f) => [f.field, f.defaultVisible])), [gridSchema])
  const columnRegistry: ColumnRegistryEntry[] = useMemo(
    () =>
      columns.map((c) => ({
        id: String(c.id),
        label: typeof c.header === 'string' ? c.header : String(c.id),
        defaultVisible: defaultVisible.get(String(c.id)) ?? false,
        locked: c.meta?.locked,
      })),
    [columns, defaultVisible],
  )
  const columnLayout = useMemo(
    () => gridPrefs.columnLayout ?? defaultColumnLayout(columnRegistry),
    [gridPrefs.columnLayout, columnRegistry],
  )

  const sortParam = sortSpecToQueryParam(sort)
  const { data, fetchNextPage, hasNextPage, isFetchingNextPage, isLoading, isError, refetch, isRefetching } = useInfiniteQuery({
    queryKey: ['parts-articles', dealershipId, GRID_KEY, debouncedQuery, sortParam, predicates, chip],
    queryFn: async ({ pageParam }: { pageParam: string | null }) => {
      const params = new URLSearchParams()
      if (chip) params.set('chip', chip)
      if (debouncedQuery) params.set('q', debouncedQuery)
      if (sortParam) params.set('sort', sortParam)
      applyArticleFilters(params, predicates, filterFields)
      params.set('limit', '50')
      if (pageParam) params.set('cursor', pageParam)
      return api.get<PartsArticlePage>(`${base}?${params.toString()}`)
    },
    initialPageParam: null as string | null,
    getNextPageParam: (lastPage) => lastPage.nextCursor,
    enabled: gridSchema !== undefined,
  })

  const rows = useMemo(() => data?.pages.flatMap((page) => page.items) ?? [], [data])
  const total = data?.pages[0]?.total ?? null
  const totalIsEstimate = data?.pages[0]?.totalIsEstimate ?? false
  const isFiltered = debouncedQuery.length > 0 || predicates.length > 0 || chip !== null
  const currentViewName = (appliedViewId && savedViews.views.find((v) => v.id === appliedViewId)?.name) || t('parts.articles.allView')

  const applyView = (view: SavedView) => {
    setAppliedViewId(view.id)
    if (view.snapshot.sort) setSort(view.snapshot.sort)
    if (view.snapshot.columnLayout) gridPrefs.setColumnLayout(view.snapshot.columnLayout)
    if (view.snapshot.filters) setPredicates(view.snapshot.filters)
  }

  // An action the role may not write is hidden (ADR-104).
  const newArticleButton = canWrite ? (
    <Button leftSection={<Plus size={16} />} onClick={() => setCreateOpen(true)}>
      {t('parts.articles.newArticle')}
    </Button>
  ) : undefined

  return (
    <Stack gap="md">
      <Group justify="space-between">
        <Title order={2}>{t('parts.articles.title')}</Title>
        {newArticleButton}
      </Group>

      <Group gap="xs" data-testid="article-chips">
        <Button variant={chip === null ? 'filled' : 'default'} size="xs" onClick={() => updateUrl({ chip: null })}>
          {t('parts.articles.chips.all')}
        </Button>
        {ARTICLE_CHIPS.map((name) => (
          <Button
            key={name}
            variant={chip === name ? 'filled' : 'default'}
            size="xs"
            onClick={() => updateUrl({ chip: chip === name ? null : name })}
          >
            {t(`parts.articles.chips.${name}`)}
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
            searchPlaceholder={t('parts.articles.searchPlaceholder')}
            density={density}
            onDensityChange={setDensity}
            onRefresh={() => refetch()}
            refreshing={isRefetching}
            filterSlot={
              <ViewsAndFilters
                labels={viewsAndFiltersLabels}
                currentViewName={currentViewName}
                views={savedViews.views}
                onApplyView={applyView}
                onSaveCurrentAsView={(name) =>
                  savedViews.saveView(name, { sort, columnLayout: gridPrefs.columnLayout ?? undefined, filters: predicates })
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
              <ColumnConfigPanel registry={columnRegistry} layout={columnLayout} onLayoutChange={gridPrefs.setColumnLayout} labels={columnPanelLabels} />
            }
          />
        }
      >
        <DataGrid<PartsArticleSummary>
          columns={columns}
          rows={rows}
          getRowId={(row) => row.id}
          sort={sort}
          onSortChange={setSort}
          sortableFields={sortableFields}
          density={density}
          rowHref={(row) => articleHref(row.id)}
          linkComponent={Link}
          // The row menu: what can be done to an article; its actions join with the dialogs.
          rowActions={(row) =>
            buildArticleRowMenu(t, row, {
              onOpen: () => navigate(articleHref(row.id)),
              // Every change opens on the article's page, which holds the article (and its version) it changes.
              ...(canWrite
                ? {
                    onEdit: () => navigate(`${articleHref(row.id)}?dialog=edit`),
                    onSuccessor: () => navigate(`${articleHref(row.id)}?dialog=successor`),
                    onAlternative: () => navigate(`${articleHref(row.id)}?dialog=alternative`),
                    onCheck: () => navigate(`${articleHref(row.id)}?dialog=check`),
                    onDeactivate: () => navigate(`${articleHref(row.id)}?dialog=deactivate`),
                    onActivate: () => navigate(`${articleHref(row.id)}?dialog=activate`),
                    ...(shelfModule
                      ? {
                          onKeepOnShelf: () => navigate(`${articleHref(row.id)}?dialog=keep`),
                          onTakeOffShelf: () => navigate(`${articleHref(row.id)}?dialog=takeoff`),
                        }
                      : {}),
                    onMerge: () => navigate(`${articleHref(row.id)}?dialog=merge`),
                  }
                : {}),
            })
          }
          // A failed schema read is said, never an endless skeleton.
          loading={!schemaFailed && (isLoading || gridSchema === undefined)}
          refetching={isRefetching && !isLoading}
          fetchingNextPage={isFetchingNextPage}
          hasNextPage={Boolean(hasNextPage)}
          onLoadMore={() => fetchNextPage()}
          error={isError || schemaFailed ? t('parts.articles.loadError') : null}
          onRetry={() => (schemaFailed ? void refetchSchema() : void refetch())}
          total={total}
          totalIsEstimate={totalIsEstimate}
          isFiltered={isFiltered}
          columnLayout={columnLayout}
          onColumnLayoutChange={gridPrefs.setColumnLayout}
          labels={dataGridLabels}
          emptyState={{
            icon: <Cog size={24} />,
            title: t('parts.articles.emptyState.title'),
            description: t('parts.articles.emptyState.description'),
            action: newArticleButton,
          }}
          emptyFilteredState={{
            icon: <Cog size={24} />,
            title: t('parts.articles.emptyFilteredState.title'),
            description: t('parts.articles.emptyFilteredState.description'),
            action: (
              <Button
                variant="default"
                onClick={() => {
                  setQuery('')
                  setPredicates([])
                  updateUrl({ chip: null })
                }}
              >
                {t('parts.articles.emptyFilteredState.action')}
              </Button>
            ),
          }}
        />
      </OverviewShellRegion>

      <ArticleDialog
        opened={createOpen}
        onClose={() => setCreateOpen(false)}
        onSaved={(article) => {
          setCreateOpen(false)
          void queryClient.invalidateQueries({ queryKey: ['parts-articles'] })
          navigate(articleHref(article.id))
        }}
      />
    </Stack>
  )
}
