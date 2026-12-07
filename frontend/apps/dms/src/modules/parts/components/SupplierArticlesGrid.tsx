import { useEffect, useMemo, useState } from 'react'
import { Stack } from '@mantine/core'
import { useDebouncedValue } from '@mantine/hooks'
import { useInfiniteQuery, useQuery } from '@tanstack/react-query'
import { Cog } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import {
  ActionBar,
  ColumnConfigPanel,
  type ColumnRegistryEntry,
  DataGrid,
  defaultColumnLayout,
  type SortSpec,
  sortSpecToQueryParam,
} from '@nexotec/ui-kit'
import { api } from '../../../api/client'
import type { GridSchemaRead, PartsArticlePage, PartsArticleSummary } from '../../../api/types'
import { useAuth } from '../../../auth/AuthContext'
import { useCanWrite } from '../../../auth/useCanWrite'
import { useActionBarLabels } from '../../../hooks/useActionBarLabels'
import { useColumnPanelLabels } from '../../../hooks/useColumnPanelLabels'
import { useDataGridLabels } from '../../../hooks/useDataGridLabels'
import { useGridPreferences } from '../../../hooks/useGridPreferences'
import { useSortInUrl } from '../../../hooks/useSortInUrl'
import { useUiPreferencesContext } from '../../../hooks/UiPreferencesContext'
import { sortableFieldsOf } from '../../../shared/gridSchema'
import { articleHref } from '../partsOptions'
import { articleChangesOnItsPage, articleColumnRegistry, useArticleColumns } from './articleColumns'
import { buildArticleRowMenu } from './articleRowMenu'

const GRID_KEY = 'parts.supplier.articles'
const DEFAULT_SORT: SortSpec[] = [{ field: 'number', direction: 'asc' }]

/**
 * T15 «Artikel» (KAN-963; section 3.2): the articles with a number of this supplier. A collection
 * tab is the same data grid as a list (UI/UX Specification, «Overviews — The Data Grid»): T2's
 * columns and Columns panel, the server's search, sorted on the server over the served grid schema
 * (ADR-179), read page by page, search and sort in the URL (ADR-056), layout and density the
 * user's; each row opens its article, its row menu is T2's (ADR-061). Filters on collection tabs
 * are a ticket of their own.
 */
export function SupplierArticlesGrid({ contactId }: { contactId: string }) {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const { activeDealership, entitlements } = useAuth()
  const dealershipId = activeDealership?.id ?? ''
  const base = `/dealerships/${dealershipId}/parts/articles`
  const canWrite = useCanWrite('parts_articles')
  const shelfModule = entitlements.includes('parts')
  const labels = useDataGridLabels()
  const actionBarLabels = useActionBarLabels()
  const columnPanelLabels = useColumnPanelLabels()
  const { density, setDensity } = useUiPreferencesContext()
  // The search is the server's (decision 141), in the URL beside the tab (ADR-056).
  const [searchParams, setSearchParams] = useSearchParams()
  const [query, setQuery] = useState(() => searchParams.get('articlesQ') ?? '')
  const [debouncedQuery] = useDebouncedValue(query, 250)
  useEffect(() => {
    setSearchParams(
      (prev) => {
        const params = new URLSearchParams(prev)
        if (debouncedQuery) params.set('articlesQ', debouncedQuery)
        else params.delete('articlesQ')
        return params
      },
      { replace: true },
    )
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [debouncedQuery])
  const gridPrefs = useGridPreferences(GRID_KEY, { sort: DEFAULT_SORT })
  const [urlSort, setSort] = useSortInUrl(gridPrefs, 'articlesSort')

  const { data: gridSchema, isError: schemaFailed, refetch: refetchSchema } = useQuery({
    queryKey: ['grid-schema', 'parts-articles', dealershipId],
    queryFn: () => api.get<GridSchemaRead>(`${base}/grid-schema`),
    staleTime: Infinity,
    enabled: dealershipId !== '',
  })
  const sortableFields = useMemo(() => sortableFieldsOf(gridSchema), [gridSchema])
  // A sort the schema does not offer is narrowed away, never sent.
  const sort = urlSort.filter((s) => sortableFields.has(s.field))
  const columns = useArticleColumns()
  const columnRegistry: ColumnRegistryEntry[] = useMemo(() => articleColumnRegistry(columns, gridSchema), [columns, gridSchema])
  const columnLayout = useMemo(() => gridPrefs.columnLayout ?? defaultColumnLayout(columnRegistry), [gridPrefs.columnLayout, columnRegistry])

  const sortParam = sortSpecToQueryParam(sort)
  const { data, fetchNextPage, hasNextPage, isFetchingNextPage, isLoading, isError, refetch, isRefetching } = useInfiniteQuery({
    queryKey: ['parts-articles', dealershipId, GRID_KEY, contactId, sortParam, debouncedQuery],
    queryFn: ({ pageParam }: { pageParam: string | null }) => {
      const params = new URLSearchParams({ supplierContactId: contactId, limit: '50' })
      if (sortParam) params.set('sort', sortParam)
      if (debouncedQuery) params.set('q', debouncedQuery)
      if (pageParam) params.set('cursor', pageParam)
      return api.get<PartsArticlePage>(`${base}?${params.toString()}`)
    },
    initialPageParam: null as string | null,
    getNextPageParam: (lastPage) => lastPage.nextCursor,
    enabled: gridSchema !== undefined && contactId !== '',
  })
  const rows = useMemo(() => data?.pages.flatMap((page) => page.items) ?? [], [data])

  return (
    <Stack gap="sm">
      <ActionBar
        labels={actionBarLabels}
        searchValue={query}
        onSearchChange={setQuery}
        searchPlaceholder={t('parts.articles.searchPlaceholder')}
        density={density}
        onDensityChange={setDensity}
        onRefresh={() => void refetch()}
        refreshing={isRefetching}
        columnsSlot={
          <ColumnConfigPanel registry={columnRegistry} layout={columnLayout} onLayoutChange={gridPrefs.setColumnLayout} labels={columnPanelLabels} />
        }
      />
      <DataGrid<PartsArticleSummary>
        ariaLabel={t('parts.supplier.tabs.articles')}
        columns={columns}
        rows={rows}
        getRowId={(row) => row.id}
        sort={sort}
        onSortChange={setSort}
        sortableFields={sortableFields}
        density={density}
        rowHref={(row) => articleHref(row.id)}
        linkComponent={Link}
        rowActions={(row) =>
          buildArticleRowMenu(t, row, {
            onOpen: () => navigate(articleHref(row.id)),
            ...articleChangesOnItsPage(navigate, row.id, { canWrite, shelfModule }),
          })
        }
        loading={!schemaFailed && (isLoading || gridSchema === undefined)}
        refetching={isRefetching && !isLoading}
        fetchingNextPage={isFetchingNextPage}
        hasNextPage={Boolean(hasNextPage)}
        onLoadMore={() => fetchNextPage()}
        error={isError || schemaFailed ? t('parts.supplier.articlesError') : null}
        onRetry={() => (schemaFailed ? void refetchSchema() : void refetch())}
        total={data?.pages[0]?.total ?? null}
        totalIsEstimate={data?.pages[0]?.totalIsEstimate ?? false}
        isFiltered={debouncedQuery !== ''}
        columnLayout={columnLayout}
        onColumnLayoutChange={gridPrefs.setColumnLayout}
        labels={labels}
        emptyState={{ icon: <Cog size={24} />, title: t('parts.supplier.noArticles'), description: t('parts.supplier.noArticlesHint') }}
      />
    </Stack>
  )
}
