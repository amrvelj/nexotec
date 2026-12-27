import { useMemo, useState } from 'react'
import { Button } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { CheckCircle2, Download, FileArchive } from 'lucide-react'
import {
  Badge,
  DataGrid,
  defaultColumnLayout,
  FilterEditor,
  type FilterPredicate,
  GridFilterPanel,
  gridFilterChips,
  GridToolbar,
  type GridToolbarView,
  offeredPredicates,
  type SavedView,
  sortRowsInBrowser,
  toggleColumnVisibility,
  type BadgeTone,
  type GridColumnDef,
  type RowMenuGroups,
} from '@nexotec/ui-kit'
import type { ExportJobKind, ExportJobStatus, ExportRead } from '../../../../api/types'
import { useDataGridLabels } from '../../../../shared/grid/useDataGridLabels'
import { useGridToolbarLabels } from '../../../../shared/grid/useGridToolbarLabels'
import { useFilterEditorLabels } from '../../../../shared/grid/useFilterEditorLabels'
import { useGridFilterPanelLabels, useGridSortedByLabel, useHeadingFilterLabels } from '../../../../shared/grid/useGridFilterLabels'
import { useFilterConditionLabels } from '../../../../shared/grid/useFilterConditionLabels'
import { useSavedViews } from '../../../../shared/grid/useSavedViews'
import { parseFiltersParam } from '../../../../shared/grid/filtersParam'
import { useSearchParamsPatch } from '../../../../shared/useSearchParamsPatch'
import { buildExportFilterFields, filterExports } from './exportFilters'
import { useGridPreferences } from '../../../../shared/grid/useGridPreferences'
import { useSortInUrl } from '../../../../shared/grid/useSortInUrl'
import { useUiPreferencesContext } from '../../../../shared/UiPreferencesContext'
import { toSwissLocale, type SupportedLanguage } from '../../../../i18n'
import { columnRegistryOf } from '../../../../shared/grid/columnRegistry'
import { formatDateTime } from '../../../../shared/format'
import { formatByteSize } from './formatByteSize'

const STATUS_TONE: Record<ExportJobStatus, BadgeTone> = {
  requested: 'informational',
  ready: 'success',
  failed: 'destructive',
  expired: 'slate',
}

export function ExportStatusBadge({ status }: { status: ExportJobStatus }) {
  const { t } = useTranslation()
  return (
    <Badge tone={STATUS_TONE[status]} dot>
      {t(`dataExport.status.${status}`)}
    </Badge>
  )
}

interface Props {
  gridKey: string
  ariaLabel: string
  exports: ExportRead[]
  loading: boolean
  /** The platform page shows the kind and staff's reason too. */
  showKind?: boolean
  /** Undefined: the row offers no download (an export that is not theirs). */
  onDownload?: (row: ExportRead) => void
  /** Only exports of this kind download here (staff hand over an archive export, never the manager's own). */
  downloadableKind?: ExportJobKind
  /** Undefined: the row offers no acknowledgement (no write, or not the manager's own). */
  onAcknowledge?: (row: ExportRead) => void
  /** The toolbar's refresh: the host reads the exports again; the button turns until that read ends. The host's own
   * polling while an export is produced does not turn it — only a refresh the user asked for. */
  onRefresh: () => Promise<unknown>
}

/**
 * KAN-218 — the exports of one Betrieb (Verwaltung › Erweitert › Datenexport
 * and the platform's offboarding page): a short list, sorted in the browser
 * (ADR-158), the sort in the URL (ADR-056), one row menu per row (ADR-061).
 *
 * KAN-1207 (UIR-04): on the toolbar line — «Alle» and the user's own views,
 * «Filter» on every column, «Ansicht» (row height, columns) and the host's
 * refresh; no search, as the list never had one (ADR-418). It filters in the
 * browser as it sorts (ADR-338), the filters in the URL under the grid's own key
 * (`<gridKey>Filters`) beside its sort.
 */
export function ExportsGrid({ gridKey, ariaLabel, exports, loading, showKind = false, onDownload, downloadableKind, onAcknowledge, onRefresh }: Props) {
  const { t, i18n } = useTranslation()
  const labels = useDataGridLabels()
  const toolbarLabels = useGridToolbarLabels()
  const conditionLabels = useFilterConditionLabels()
  const editorLabels = useFilterEditorLabels()
  const filterPanelLabels = useGridFilterPanelLabels()
  const headingFilterLabels = useHeadingFilterLabels()
  const sortedBy = useGridSortedByLabel()
  const locale = toSwissLocale(i18n.language as SupportedLanguage)
  const { density, setDensity } = useUiPreferencesContext()
  const gridPrefs = useGridPreferences(gridKey, { sort: [{ field: 'createdAt', direction: 'desc' }] })
  const [sort, setSort] = useSortInUrl(gridPrefs, `${gridKey}Sort`)
  const savedViews = useSavedViews(gridKey)
  const [appliedViewId, setAppliedViewId] = useState<string | null>(null)
  const [searchParams, patchSearchParams] = useSearchParamsPatch()
  const filtersKey = `${gridKey}Filters`
  const [refreshing, setRefreshing] = useState(false)
  const refresh = () => {
    setRefreshing(true)
    void onRefresh().finally(() => setRefreshing(false))
  }
  const columns: GridColumnDef<ExportRead>[] = useMemo(() => {
    const stamp = (value: string | null) => (value ? formatDateTime(value, locale) : '—')
    return [
      {
        id: 'createdAt',
        header: t('dataExport.columns.requestedAt'),
        cell: ({ row }) => formatDateTime(row.original.createdAt, locale),
        meta: { pinned: 'left', locked: true, width: 160, sortField: 'createdAt', sortValue: (row) => row.createdAt },
      },
      ...(showKind
        ? [
            {
              id: 'kind',
              header: t('dataExport.columns.kind'),
              cell: ({ row }: { row: { original: ExportRead } }) => t(`dataExport.kind.${row.original.kind}`),
              // Wide enough for «Export des Betriebs», the longer kind (KAN-1207).
              meta: { fitChars: 18, sortField: 'kind', sortValue: (row: ExportRead) => row.kind },
            } satisfies GridColumnDef<ExportRead>,
            {
              id: 'reason',
              header: t('dataExport.columns.reason'),
              cell: ({ row }: { row: { original: ExportRead } }) => row.original.reason ?? '—',
              // A reason may be long: it ends in «…» and names itself on hover (`ui-grid-keys.md`).
              meta: { width: 150, sortField: 'reason', sortValue: (row: ExportRead) => row.reason ?? '' },
            } satisfies GridColumnDef<ExportRead>,
          ]
        : []),
      {
        id: 'status',
        header: t('dataExport.columns.status'),
        cell: ({ row }) => <ExportStatusBadge status={row.original.status} />,
        // Wide enough for the «Fehlgeschlagen» badge.
        meta: { fitChars: 14, sortField: 'status', sortValue: (row) => row.status },
      },
      {
        id: 'producedAt',
        header: t('dataExport.columns.producedAt'),
        cell: ({ row }) => stamp(row.original.producedAt),
        // A stamp «dd.MM.yyyy HH:mm» whole, as «Angefordert» (KAN-1207).
        meta: { fitChars: 14, sortField: 'producedAt', sortValue: (row) => row.producedAt ?? '' },
      },
      {
        id: 'downloadExpiresAt',
        header: t('dataExport.columns.downloadExpiresAt'),
        cell: ({ row }) => (row.original.status === 'ready' ? stamp(row.original.downloadExpiresAt) : '—'),
        meta: { fitChars: 14, sortField: 'downloadExpiresAt', sortValue: (row) => row.downloadExpiresAt ?? '' },
      },
      {
        id: 'byteSize',
        header: t('dataExport.columns.size'),
        cell: ({ row }) => formatByteSize(row.original.byteSize),
        meta: { align: 'right', sortField: 'byteSize', sortValue: (row) => row.byteSize ?? 0 },
      },
      {
        id: 'acknowledgedAt',
        header: t('dataExport.columns.acknowledgedAt'),
        cell: ({ row }) => stamp(row.original.acknowledgedAt),
        meta: { fitChars: 14, sortField: 'acknowledgedAt', sortValue: (row) => row.acknowledgedAt ?? '' },
      },
    ]
  }, [t, locale, showKind])
  const columnRegistry = useMemo(() => columnRegistryOf(columns), [columns])
  const columnLayout = useMemo(() => gridPrefs.columnLayout ?? defaultColumnLayout(columnRegistry), [gridPrefs.columnLayout, columnRegistry])
  // KAN-1207: every column filters, in the browser as the list sorts (ADR-338); the filters are in the URL.
  const filterFields = useMemo(() => buildExportFilterFields(t, showKind), [t, showKind])
  const filtersParam = searchParams.get(filtersKey)
  // A predicate from the URL or a saved view that this grid does not apply is neither applied nor shown (ADR-102).
  const predicates = useMemo(() => offeredPredicates(parseFiltersParam(filtersParam), filterFields), [filtersParam, filterFields])
  const setPredicates = (next: FilterPredicate[]) => patchSearchParams({ [filtersKey]: next.length > 0 ? JSON.stringify(next) : null })
  /** A field's one filter (ADR-102) replaced, or dropped with `null`: the view is now the user's own. */
  const setFieldFilter = (fieldId: string, next: FilterPredicate | null) => {
    setPredicates([...predicates.filter((p) => p.fieldId !== fieldId), ...(next ? [next] : [])])
    setAppliedViewId(null)
  }
  const filtered = useMemo(() => filterExports(exports, predicates, filterFields, locale), [exports, predicates, filterFields, locale])
  const rows = useMemo(() => sortRowsInBrowser(filtered, sort, columns, locale), [filtered, sort, columns, locale])

  // The toolbar line (ADR-377 (1)): one standard view, «Alle», with every export; the user's own views follow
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
    { id: 'all', label: t('dataExport.views.all'), count: loading ? null : exports.length },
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
  const clearFilters = () => {
    setPredicates([])
    setAppliedViewId(null)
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
        onClearAll: clearFilters,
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
      onRefresh={refresh}
      refreshing={refreshing}
      labels={toolbarLabels}
    />
  )

  // ADR-061: the one definition of what can be done to an export from the list.
  const rowMenu = (row: ExportRead): RowMenuGroups => {
    const notReady = row.status !== 'ready' ? t(`dataExport.rowMenu.notReady.${row.status}`) : undefined
    const edit = []
    if (onDownload) {
      const why = downloadableKind && row.kind !== downloadableKind ? t('dataExport.rowMenu.managersOwn') : notReady
      edit.push({
        label: t('dataExport.rowMenu.download'),
        icon: <Download size={16} />,
        onClick: () => onDownload(row),
        disabled: Boolean(why),
        disabledReason: why,
      })
    }
    if (onAcknowledge && row.kind === 'self_service') {
      const why = row.acknowledgedAt ? t('dataExport.rowMenu.alreadyAcknowledged') : notReady
      edit.push({
        label: t('dataExport.rowMenu.acknowledge'),
        icon: <CheckCircle2 size={16} />,
        onClick: () => onAcknowledge(row),
        disabled: Boolean(why),
        disabledReason: why,
      })
    }
    return { edit }
  }

  return (
    <DataGrid<ExportRead>
      ariaLabel={ariaLabel}
      columns={columns}
      rows={rows}
      getRowId={(row) => row.id}
      sort={sort}
      onSortChange={setSort}
      density={density}
      loading={loading}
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
      emptyState={{ icon: <FileArchive size={24} />, title: t('dataExport.empty.title'), description: t('dataExport.empty.description') }}
      emptyFilteredState={{
        icon: <FileArchive size={24} />,
        title: t('dataExport.emptyFiltered.title'),
        description: t('dataExport.emptyFiltered.description'),
        action: (
          <Button variant="default" onClick={clearFilters}>
            {t('dataExport.emptyFiltered.action')}
          </Button>
        ),
      }}
      rowActions={rowMenu}
      columnLayout={columnLayout}
      onColumnLayoutChange={gridPrefs.setColumnLayout}
    />
  )
}
