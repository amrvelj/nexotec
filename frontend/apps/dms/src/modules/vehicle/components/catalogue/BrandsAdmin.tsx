import { useEffect, useMemo, useState } from 'react'
import { Alert, Button, Group, Stack, TextInput } from '@mantine/core'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Pencil, Plus, Tags } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import {
  DataGrid,
  FilterEditor,
  type FilterPredicate,
  FormDialog,
  GridFilterPanel,
  gridFilterChips,
  GridToolbar,
  type GridToolbarView,
  offeredPredicates,
  type SavedView,
  toggleColumnVisibility,
  defaultColumnLayout,
  sortRowsInBrowser,
  type GridColumnDef,
  type RowMenuGroups,
} from '@nexotec/ui-kit'
import { api } from '../../../../api/client'
import type { BrandPage, BrandRead } from '../../../../api/types'
import { useDataGridLabels } from '../../../../shared/grid/useDataGridLabels'
import { useGridToolbarLabels } from '../../../../shared/grid/useGridToolbarLabels'
import { useFilterEditorLabels } from '../../../../shared/grid/useFilterEditorLabels'
import { useGridFilterPanelLabels, useGridSortedByLabel, useHeadingFilterLabels } from '../../../../shared/grid/useGridFilterLabels'
import { useFilterConditionLabels } from '../../../../shared/grid/useFilterConditionLabels'
import { useSavedViews } from '../../../../shared/grid/useSavedViews'
import { useGridPreferences } from '../../../../shared/grid/useGridPreferences'
import { useSortInUrl } from '../../../../shared/grid/useSortInUrl'
import { columnRegistryOf } from '../../../../shared/grid/columnRegistry'
import { parseFiltersParam } from '../../../../shared/grid/filtersParam'
import { buildBrandFilterFields, filterBrands } from './brandFilters'
import { useIdempotencyKey } from '../../../../shared/useIdempotencyKey'
import { useUiPreferencesContext } from '../../../../shared/UiPreferencesContext'
import { toSwissLocale, type SupportedLanguage } from '../../../../i18n'
import { apiRefusalText } from '../../../../shared/apiRefusal'
import { formatDateTime } from '../../../../shared/format'
import { useMissingFields } from '../../../../shared/useMissingFields'
import { useSearchParamsPatch } from '../../../../shared/useSearchParamsPatch'

const QUERY_KEY = ['vehicle-mdm', 'brands', 'admin']
const GRID_KEY = 'vehicle.catalogue.brands'
/** The catalogue page's tabs share its URL: the brands keep their own keys (ADR-056). */
const FILTERS_PARAM = 'brandsFilters'

/** ADR-061: the one definition of what can be done to a brand. Brands have
 * no detail screen, so the grid's row menu is its only surface. */
export function brandRowMenu(t: (key: string) => string, onEdit: () => void): RowMenuGroups {
  return { edit: [{ label: t('brandsAdmin.edit'), icon: <Pencil size={16} />, onClick: onEdit, shortcut: 'edit' }] }
}

/**
 * KAN-448 — brand create and edit on the Catalogue page (`?tab=brands`),
 * against `GET/POST /v1/vehicle-mdm/brands` and `PATCH …/{id}`. Brands are
 * canonical, platform-wide reference data (ADR-075: variant master data is
 * global), so the write is platform staff's (`require_access_role()`), and
 * the host page shows this tab to them only. A brand's code is its key and
 * is set once; the name can be edited (If-Match on its version). A refusal
 * is said in the UI language (KAN-398).
 *
 * KAN-1207 (UIR-04): on the toolbar line — «Alle» and the user's own
 * views, the search (`brandsQ`), «Filter» on every column, «Ansicht» (row
 * height, columns) and refresh. The list is read whole, so it sorts and
 * filters in the browser (ADR-158, ADR-338), each in the URL under its own
 * key (`brandsSort`, `brandsFilters`) beside the other tabs'. «Marke erfassen»
 * stays above the grid.
 */
export function BrandsAdmin() {
  const { t, i18n } = useTranslation()
  const locale = toSwissLocale(i18n.language as SupportedLanguage)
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
  const [sort, setSort] = useSortInUrl(gridPrefs, 'brandsSort')
  const { density, setDensity } = useUiPreferencesContext()
  const queryClient = useQueryClient()
  // ADR-056: the search is grid state, so it lives in the URL (`?brandsQ=`).
  const [searchParams, patchSearchParams] = useSearchParamsPatch()
  const [query, setQuery] = useState(() => searchParams.get('brandsQ') ?? '')
  useEffect(() => {
    patchSearchParams({ brandsQ: query.trim() ? query : null })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [query])
  // `null` creates a brand; a brand edits that one; `undefined` is closed.
  const [editing, setEditing] = useState<BrandRead | null | undefined>(undefined)
  const [code, setCode] = useState('')
  const [displayName, setDisplayName] = useState('')
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const createKey = useIdempotencyKey()

  // Every brand, page by page: the endpoint takes no search, and a few
  // hundred brands at most is one screen's worth — the search below then
  // finds a brand whether or not it was on the first page.
  const { data, isLoading, isError, refetch, isRefetching } = useQuery({
    queryKey: QUERY_KEY,
    queryFn: async () => {
      const brands: BrandRead[] = []
      let cursor: string | null = null
      do {
        const params = new URLSearchParams({ limit: '100' })
        if (cursor) params.set('cursor', cursor)
        const page: BrandPage = await api.get<BrandPage>(`/vehicle-mdm/brands?${params.toString()}`)
        brands.push(...page.items)
        cursor = page.nextCursor
      } while (cursor)
      return brands
    },
  })
  const allRows = useMemo(() => data ?? [], [data])
  const needle = query.trim().toLocaleLowerCase()
  const searched = useMemo(
    () => (needle ? allRows.filter((b) => b.code.toLocaleLowerCase().includes(needle) || b.displayName.toLocaleLowerCase().includes(needle)) : allRows),
    [allRows, needle],
  )
  // KAN-1207: every column filters, in the browser as the list sorts (ADR-338); the filters are in the URL.
  const filterFields = useMemo(() => buildBrandFilterFields(t), [t])
  const filtersParam = searchParams.get(FILTERS_PARAM)
  // A predicate from the URL or a saved view that this grid does not apply is neither applied nor shown (ADR-102).
  const predicates = useMemo(() => offeredPredicates(parseFiltersParam(filtersParam), filterFields), [filtersParam, filterFields])
  const setPredicates = (next: FilterPredicate[]) => patchSearchParams({ [FILTERS_PARAM]: next.length > 0 ? JSON.stringify(next) : null })
  /** A field's one filter (ADR-102) replaced, or dropped with `null`: the view is now the user's own. */
  const setFieldFilter = (fieldId: string, next: FilterPredicate | null) => {
    setPredicates([...predicates.filter((p) => p.fieldId !== fieldId), ...(next ? [next] : [])])
    setAppliedViewId(null)
  }
  const filtered = useMemo(() => filterBrands(searched, predicates, filterFields, locale), [searched, predicates, filterFields, locale])

  // KAN-847: the submit is never held back; it says what is missing and sends nothing.
  const missing = useMissingFields({
    code: editing === null && code.trim() === '' ? t('brandsAdmin.missing.code') : undefined,
    displayName: displayName.trim() === '' ? t('brandsAdmin.missing.displayName') : undefined,
  })

  const open = (brand: BrandRead | null) => {
    missing.reset()
    setEditing(brand)
    setCode(brand?.code ?? '')
    setDisplayName(brand?.displayName ?? '')
    setError(null)
    if (brand === null) createKey.renew()
  }

  const save = async () => {
    if (editing === undefined || !missing.guard()) return
    setSaving(true)
    setError(null)
    try {
      if (editing === null) {
        const body = { code: code.trim(), displayName: displayName.trim() }
        await api.post<BrandRead>('/vehicle-mdm/brands', body, createKey.headers(body))
        createKey.renew()
      } else {
        await api.patch<BrandRead>(`/vehicle-mdm/brands/${editing.id}`, { displayName: displayName.trim() }, { 'If-Match': String(editing.version) })
      }
      setEditing((open) => (open === editing ? undefined : open))
      await queryClient.invalidateQueries({ queryKey: QUERY_KEY })
    } catch (err) {
      setError(apiRefusalText(t, err, 'brandsAdmin.saveFailed'))
    } finally {
      setSaving(false)
    }
  }

  const columns: GridColumnDef<BrandRead>[] = useMemo(
    () => [
      {
        id: 'displayName',
        header: t('brandsAdmin.columns.displayName'),
        cell: ({ row }) => row.original.displayName,
        meta: { locked: true, sortField: 'displayName', sortValue: (brand) => brand.displayName },
      },
      {
        id: 'code',
        header: t('brandsAdmin.columns.code'),
        cell: ({ row }) => <span style={{ fontFamily: 'monospace' }}>{row.original.code}</span>,
        meta: { sortField: 'code', sortValue: (brand) => brand.code },
      },
      {
        id: 'updatedAt',
        header: t('brandsAdmin.columns.updatedAt'),
        cell: ({ row }) => formatDateTime(row.original.updatedAt, locale),
        meta: { align: 'right', sortField: 'updatedAt', sortValue: (brand) => brand.updatedAt },
      },
      {
        id: 'createdAt',
        header: t('brandsAdmin.columns.createdAt'),
        cell: ({ row }) => formatDateTime(row.original.createdAt, locale),
        meta: { align: 'right', sortField: 'createdAt', sortValue: (brand) => brand.createdAt },
      },
    ],
    [t, locale],
  )
  const columnRegistry = useMemo(() => columnRegistryOf(columns), [columns])
  const columnLayout = useMemo(() => gridPrefs.columnLayout ?? defaultColumnLayout(columnRegistry), [gridPrefs.columnLayout, columnRegistry])
  // ADR-158: read whole, so sorted in the browser; no sort keeps the endpoint's order.
  const rows = useMemo(() => sortRowsInBrowser(filtered, sort, columns, locale), [filtered, sort, columns, locale])

  // The toolbar line (ADR-377 (1)): one standard view, «Alle», with every brand; the user's own views follow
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
    { id: 'all', label: t('brandsAdmin.views.all'), count: data ? allRows.length : null },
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
      search={{ value: query, onChange: setQuery, placeholder: t('brandsAdmin.searchPlaceholder') }}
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
      <Group justify="flex-end">
        <Button leftSection={<Plus size={16} />} onClick={() => open(null)}>
          {t('brandsAdmin.create')}
        </Button>
      </Group>

      <DataGrid<BrandRead>
        columns={columns}
        rows={rows}
        getRowId={(row) => row.id}
        sort={sort}
        onSortChange={setSort}
        density={density}
        loading={isLoading}
        fetchingNextPage={false}
        hasNextPage={false}
        onLoadMore={() => {}}
        error={isError ? t('brandsAdmin.loadError') : null}
        onRetry={() => refetch()}
        total={rows.length}
        totalIsEstimate={false}
        isFiltered={needle.length > 0 || predicates.length > 0}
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
        rowActions={(row) => brandRowMenu(t, () => open(row))}
        emptyState={{ icon: <Tags size={24} />, title: t('brandsAdmin.emptyState.title'), description: t('brandsAdmin.emptyState.description') }}
        emptyFilteredState={{
          icon: <Tags size={24} />,
          title: t('brandsAdmin.emptyFilteredState.title'),
          description: t('brandsAdmin.emptyFilteredState.description'),
          action: (
            <Button
              variant="default"
              onClick={() => {
                setQuery('')
                setPredicates([])
                setAppliedViewId(null)
              }}
            >
              {t('brandsAdmin.emptyFilteredState.action')}
            </Button>
          ),
        }}
      />

      <FormDialog
        opened={editing !== undefined}
        onClose={() => setEditing(undefined)}
        title={editing ? t('brandsAdmin.editTitle') : t('brandsAdmin.createTitle')}
        onSubmit={save}
        submitLabel={t('common.save')}
        cancelLabel={t('common.cancel')}
        submitting={saving}
      >
        <Stack gap="md">
          <TextInput
            label={t('brandsAdmin.fields.code')}
            value={code}
            onChange={(e) => setCode(e.currentTarget.value)}
            maxLength={64}
            required={editing === null}
            readOnly={editing !== null && editing !== undefined}
            error={missing.error('code')}
            data-autofocus={editing === null ? true : undefined}
          />
          <TextInput
            label={t('brandsAdmin.fields.displayName')}
            value={displayName}
            onChange={(e) => setDisplayName(e.currentTarget.value)}
            maxLength={120}
            required
            error={missing.error('displayName')}
          />
          {error && (
            <Alert color="red" role="alert">
              {error}
            </Alert>
          )}
        </Stack>
      </FormDialog>
    </Stack>
  )
}
