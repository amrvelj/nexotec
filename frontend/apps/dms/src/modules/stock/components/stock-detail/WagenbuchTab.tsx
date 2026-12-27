import { useCallback, useId, useMemo, useState } from 'react'
import { Button } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { BookOpen } from 'lucide-react'
import {
  DataGrid,
  FilterEditor,
  type FilterPredicate,
  GridFilterPanel,
  gridFilterChips,
  GridToolbar,
  type GridToolbarView,
  offeredPredicates,
  radius,
  type SavedView,
  semantic,
  slate,
  sortRowsInBrowser,
  spacing,
  type GridColumnDef,
  type SortSpec,
} from '@nexotec/ui-kit'
import { useReadsWithPrices } from '../../../../auth/useReadsWithPrices'
import { useDataGridLabels } from '../../../../shared/grid/useDataGridLabels'
import { useGridToolbarLabels } from '../../../../shared/grid/useGridToolbarLabels'
import { useFilterEditorLabels } from '../../../../shared/grid/useFilterEditorLabels'
import { useGridFilterPanelLabels, useGridSortedByLabel, useHeadingFilterLabels } from '../../../../shared/grid/useGridFilterLabels'
import { useFilterConditionLabels } from '../../../../shared/grid/useFilterConditionLabels'
import { useSavedViews } from '../../../../shared/grid/useSavedViews'
import { useSearchParamsPatch } from '../../../../shared/useSearchParamsPatch'
import { parseFiltersParam } from '../../../../shared/grid/filtersParam'
import { buildWagenbuchFilterFields, effectOnResult, filterWagenbuch } from './wagenbuchFilters'
import { useGridPreferences } from '../../../../shared/grid/useGridPreferences'
import { useSortInUrl } from '../../../../shared/grid/useSortInUrl'
import { useUiPreferencesContext } from '../../../../shared/UiPreferencesContext'
import { formatCurrencyChf, formatDate, formatSignedCurrencyChf } from '../../../../shared/format'
import { translatedLedgerCategoryLabel } from '../../stockOptions'
import { RecordCostDialog } from './RecordCostDialog'
import type { LedgerCategory, LedgerEntryRead } from '../../../../api/types'

interface WagenbuchTabProps {
  entries: LedgerEntryRead[]
  locale: string
  onRecordCost: (data: { category: LedgerCategory; amount: string; occurredAt: string; sourceRef: string }) => Promise<void>
  /** KAN-306 — the date the car left stock, formatted; set, the Wagenbuch
   * is closed to new entries (FR-I-12, refused server-side with a 422), so
   * "record cost" is shown disabled with that reason (ADR-061). */
  leftStockDate?: string | null
  /** KAN-430: whether the user's role may book a cost (`stock_acquisition`).
   * Hidden when not; the stock detail passes the session's answer. */
  canRecordCost?: boolean
  /** KAN-1207: the toolbar's refresh — the host reads the entries again. */
  onRefresh?: () => void
  refreshing?: boolean
}

/** KAN-947: the Wagenbuch's sort in the URL (ADR-056), under a key of its own — the stock
 * detail's other tabs share the page's URL. */
const WAGENBUCH_SORT_PARAM = 'wagenbuchSort'
/** KAN-1207: its filters in the URL, under a key of their own for the same reason. */
const WAGENBUCH_FILTERS_PARAM = 'wagenbuchFilters'
const GRID_KEY = 'stock.wagenbuch'
// No sort keeps the order the server reads the entries in.
const NO_SORT: SortSpec[] = []

/**
 * § FR-I-15a — the Wagenbuch (ADR-029, entity-private, never group-
 * readable). KAN-947: read whole, so every column sorts in the browser
 * (ADR-158, the kit's `sortRowsInBrowser`), the sort in the URL as
 * `wagenbuchSort` with the user's grid preference as the fallback; a column
 * sorts by what its cell shows — the date, the category's label in the UI
 * language, the signed effect on the result (a withheld amount last), the
 * source's label. Empty values come last in either direction.
 *
 * KAN-1207 (UIR-04): on the toolbar line — «Alle» with the entries' count, the user's own views, «Filter» on every
 * column (in the browser, as it sorts: ADR-338), «Ansicht» (row height), refresh; no search (there never was one).
 * The result above and «Kosten erfassen» stay as they were; the result is always the whole Wagenbuch's.
 *
 * KAN-872: a user reading Lager «ohne Preise» sees the entries without the
 * amount column and without the result, which would both only read «—».
 */
export function WagenbuchTab({ entries, locale, onRecordCost, leftStockDate = null, canRecordCost = true, onRefresh, refreshing }: WagenbuchTabProps) {
  const { t } = useTranslation()
  const withPrices = useReadsWithPrices('stock')
  const [dialogOpen, setDialogOpen] = useState(false)
  const closedReasonId = useId()
  const dataGridLabels = useDataGridLabels()
  const toolbarLabels = useGridToolbarLabels()
  const conditionLabels = useFilterConditionLabels()
  const editorLabels = useFilterEditorLabels()
  const filterPanelLabels = useGridFilterPanelLabels()
  const headingFilterLabels = useHeadingFilterLabels()
  const sortedBy = useGridSortedByLabel()
  const savedViews = useSavedViews(GRID_KEY)
  const [appliedViewId, setAppliedViewId] = useState<string | null>(null)
  const { density, setDensity } = useUiPreferencesContext()
  const gridPrefs = useGridPreferences(GRID_KEY, { sort: NO_SORT })
  const [sort, setSort] = useSortInUrl(gridPrefs, WAGENBUCH_SORT_PARAM)
  const [searchParams, patchSearchParams] = useSearchParamsPatch()

  const columns: GridColumnDef<LedgerEntryRead>[] = useMemo(() => {
    const all: GridColumnDef<LedgerEntryRead>[] = [
      {
        id: 'occurredAt',
        header: t('stockDetail.wagenbuch.columns.occurredAt'),
        cell: ({ row }) => formatDate(row.original.occurredAt, locale),
        meta: { width: 130, sortField: 'occurredAt', sortValue: (row) => row.occurredAt },
      },
      {
        id: 'category',
        header: t('stockDetail.wagenbuch.columns.category'),
        cell: ({ row }) => translatedLedgerCategoryLabel(t, row.original.category),
        meta: { width: 220, sortField: 'category', sortValue: (row) => translatedLedgerCategoryLabel(t, row.category) },
      },
      {
        id: 'amount',
        header: t('stockDetail.wagenbuch.columns.amount'),
        cell: ({ row }) => {
          const entry = row.original
          return (
            <span style={{ color: entry.amount != null && effectOnResult(entry) > 0 ? semantic.success.text : slate[9] }}>
              {/* KAN-949: one sign, spaced as the result's negative amount: «+ CHF 24'500.00»,
                  «− CHF 480.00» (KAN-146: never «−-CHF …»). */}
              {entry.amount == null ? '—' : formatSignedCurrencyChf(effectOnResult(entry))}
            </span>
          )
        },
        meta: {
          align: 'right',
          width: 160,
          sortField: 'amount',
          // A withheld amount (KAN-872) sorts last, as an empty value.
          sortValue: (row) => (row.amount == null ? null : effectOnResult(row)),
        },
      },
      {
        id: 'source',
        header: t('stockDetail.wagenbuch.columns.source'),
        cell: ({ row }) => (
          <span style={{ color: slate[5] }}>{row.original.isAuto ? t('stockDetail.wagenbuch.auto') : t('stockDetail.wagenbuch.manual')}</span>
        ),
        meta: {
          width: 160,
          sortField: 'source',
          sortValue: (row) => (row.isAuto ? t('stockDetail.wagenbuch.auto') : t('stockDetail.wagenbuch.manual')),
        },
      },
    ]
    return withPrices ? all : all.filter((column) => column.id !== 'amount')
  }, [t, locale, withPrices])

  // KAN-1207: every column filters, in the browser as the entries sort (ADR-338); the filters are in the URL.
  // KAN-872: read «ohne Preise», the amount is no column and so no filter; nor while the entries come without theirs.
  const amountsShown = withPrices && !entries.some((e) => e.amount == null)
  const filterFields = useMemo(() => buildWagenbuchFilterFields(t, { amountsShown }), [t, amountsShown])
  const filtersParam = searchParams.get(WAGENBUCH_FILTERS_PARAM)
  // A predicate from the URL or a saved view that this grid does not apply is neither applied nor shown (ADR-102).
  const predicates = useMemo(() => offeredPredicates(parseFiltersParam(filtersParam), filterFields), [filtersParam, filterFields])
  const setPredicates = useCallback(
    (next: FilterPredicate[]) => patchSearchParams({ [WAGENBUCH_FILTERS_PARAM]: next.length > 0 ? JSON.stringify(next) : null }),
    [patchSearchParams],
  )
  /** A field's one filter (ADR-102) replaced, or dropped with `null`: the view is now the user's own. */
  const setFieldFilter = (fieldId: string, next: FilterPredicate | null) => {
    setPredicates([...predicates.filter((p) => p.fieldId !== fieldId), ...(next ? [next] : [])])
    setAppliedViewId(null)
  }
  const clearFilters = () => {
    setPredicates([])
    setAppliedViewId(null)
  }
  const filtered = useMemo(() => filterWagenbuch(entries, predicates, filterFields, locale), [entries, predicates, filterFields, locale])
  const rows = useMemo(() => sortRowsInBrowser(filtered, sort, columns, locale), [filtered, sort, columns, locale])

  // The toolbar line (ADR-377 (1)): «Alle» with every entry; the user's own views follow (KAN-1284), one the grid
  // narrowed no tab's (ADR-102).
  const applyView = (view: SavedView) => {
    setAppliedViewId(view.id)
    if (view.snapshot.sort) setSort(view.snapshot.sort)
    setPredicates(view.snapshot.filters ?? [])
  }
  const appliedView = savedViews.views.find((v) => v.id === appliedViewId)
  const ownViewId =
    appliedView && offeredPredicates(appliedView.snapshot.filters ?? [], filterFields).length === (appliedView.snapshot.filters ?? []).length
      ? appliedView.id
      : null
  const toolbarViews: GridToolbarView[] = [
    { id: 'all', label: t('stockDetail.wagenbuch.views.all'), count: entries.length },
    ...savedViews.views.map((own) => ({ id: own.id, label: own.name, own: true, isDefault: own.isDefault })),
  ]
  const selectView = (id: string) => {
    if (id === 'all') {
      clearFilters()
      return
    }
    const own = savedViews.views.find((v) => v.id === id)
    if (own) applyView(own)
  }
  /** The one filter editor (ADR-377 (2)) for a field, as a heading's sign and «Filter» open it. */
  const renderEditor = (fieldId: string, nav: { onClose: () => void; onBack?: () => void }) => {
    const field = filterFields.find((f) => f.id === fieldId)
    if (!field) return null
    return (
      <FilterEditor
        field={field}
        predicate={predicates.find((p) => p.fieldId === fieldId)}
        onChange={(next) => setFieldFilter(fieldId, next)}
        sort={{ direction: sort[0]?.field === fieldId ? sort[0].direction : null, onSort: (direction) => setSort([{ field: fieldId, direction }]) }}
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
        onSave: (name) => setAppliedViewId(savedViews.saveView(name, { sort, filters: predicates })),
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
      onRefresh={onRefresh ?? (() => {})}
      refreshing={refreshing}
      labels={toolbarLabels}
    />
  )

  const total = entries.reduce((sum, e) => sum + effectOnResult(e), 0)
  // KAN-872 PR-3: the API sends a role reading Lager «ohne Preise» the entries without their
  // amounts (null). A session read before the setting changed still draws them: «—», never CHF 0.
  const withheld = entries.some((e) => e.amount == null)

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: spacing.md }}>
      {withPrices && (
        <div
          style={{
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'center',
            padding: spacing.md,
            borderRadius: radius.md,
            backgroundColor: withheld ? slate[1] : total >= 0 ? semantic.success.surface : semantic.destructive.surface,
            color: withheld ? slate[9] : total >= 0 ? semantic.success.text : semantic.destructive.text,
          }}
        >
          <span style={{ fontWeight: 600 }}>{t('stockDetail.wagenbuch.result')}</span>
          <span style={{ fontWeight: 700, fontSize: 18 }}>{withheld ? '—' : formatCurrencyChf(total)}</span>
        </div>
      )}

      {canRecordCost && (
        <div style={{ display: 'flex', alignItems: 'center', gap: spacing.sm, flexWrap: 'wrap' }}>
          <Button
            variant="default"
            onClick={() => setDialogOpen(true)}
            disabled={Boolean(leftStockDate)}
            aria-describedby={leftStockDate ? closedReasonId : undefined}
          >
            {t('stockDetail.wagenbuch.recordButton')}
          </Button>
          {leftStockDate && (
            <span id={closedReasonId} style={{ color: slate[5], fontSize: 13 }}>
              {t('stockDetail.wagenbuch.closed', { date: leftStockDate })}
            </span>
          )}
        </div>
      )}

      <DataGrid<LedgerEntryRead>
        ariaLabel={t('stockDetail.tabs.wagenbuch')}
        columns={columns}
        rows={rows}
        getRowId={(row) => row.id}
        sort={sort}
        onSortChange={setSort}
        density={density}
        loading={false}
        fetchingNextPage={false}
        hasNextPage={false}
        onLoadMore={() => {}}
        error={null}
        total={rows.length}
        totalIsEstimate={false}
        isFiltered={predicates.length > 0}
        labels={{ ...dataGridLabels, sortedBy }}
        toolbar={toolbar}
        headingFilters={{
          columnIds: new Set(filterFields.map((f) => f.id)),
          filteredIds: new Set(predicates.map((p) => p.fieldId)),
          renderEditor: (columnId, onClose) => renderEditor(columnId, { onClose }),
          labels: headingFilterLabels,
        }}
        emptyState={{
          icon: <BookOpen size={24} />,
          title: t('stockDetail.wagenbuch.empty'),
          description: t('stockDetail.wagenbuch.emptyDescription'),
        }}
        emptyFilteredState={{
          icon: <BookOpen size={24} />,
          title: t('stockDetail.wagenbuch.emptyFiltered.title'),
          description: t('stockDetail.wagenbuch.emptyFiltered.description'),
          action: (
            <Button variant="default" size="xs" onClick={clearFilters}>
              {t('stockDetail.wagenbuch.emptyFiltered.action')}
            </Button>
          ),
        }}
      />

      <RecordCostDialog opened={dialogOpen} onClose={() => setDialogOpen(false)} onSubmit={onRecordCost} />
    </div>
  )
}
