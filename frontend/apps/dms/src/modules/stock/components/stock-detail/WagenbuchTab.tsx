import { useId, useMemo, useState } from 'react'
import { Button } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { BookOpen } from 'lucide-react'
import { DataGrid, radius, semantic, slate, sortRowsInBrowser, spacing, type GridColumnDef, type SortSpec } from '@nexotec/ui-kit'
import { useReadsWithPrices } from '../../../../auth/useReadsWithPrices'
import { useDataGridLabels } from '../../../../hooks/useDataGridLabels'
import { useGridPreferences } from '../../../../hooks/useGridPreferences'
import { useSortInUrl } from '../../../../hooks/useSortInUrl'
import { useUiPreferencesContext } from '../../../../hooks/UiPreferencesContext'
import { formatCurrencyChf, formatDate, formatSignedCurrencyChf } from '../../../../utils/format'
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
}

/** What an entry does to the result: a revenue adds its amount, a cost takes
 * it away. A counter-entry carries the negated amount (KAN-146: the storno of
 * a purchase books `einstandspreis` at −24'500), so it moves the result the
 * other way. */
function effectOnResult(entry: LedgerEntryRead): number {
  const amount = Number(entry.amount)
  return entry.direction === 'revenue' ? amount : -amount
}

/** KAN-947: the Wagenbuch's sort in the URL (ADR-056), under a key of its own — the stock
 * detail's other tabs share the page's URL. */
const WAGENBUCH_SORT_PARAM = 'wagenbuchSort'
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
 * KAN-872: a user reading Lager «ohne Preise» sees the entries without the
 * amount column and without the result, which would both only read «—».
 */
export function WagenbuchTab({ entries, locale, onRecordCost, leftStockDate = null, canRecordCost = true }: WagenbuchTabProps) {
  const { t } = useTranslation()
  const withPrices = useReadsWithPrices('stock')
  const [dialogOpen, setDialogOpen] = useState(false)
  const closedReasonId = useId()
  const dataGridLabels = useDataGridLabels()
  const { density } = useUiPreferencesContext()
  const gridPrefs = useGridPreferences('stock.wagenbuch', { sort: NO_SORT })
  const [sort, setSort] = useSortInUrl(gridPrefs, WAGENBUCH_SORT_PARAM)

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
  const rows = useMemo(() => sortRowsInBrowser(entries, sort, columns, locale), [entries, sort, columns, locale])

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
        isFiltered={false}
        labels={dataGridLabels}
        emptyState={{
          icon: <BookOpen size={24} />,
          title: t('stockDetail.wagenbuch.empty'),
          description: t('stockDetail.wagenbuch.emptyDescription'),
        }}
      />

      <RecordCostDialog opened={dialogOpen} onClose={() => setDialogOpen(false)} onSubmit={onRecordCost} />
    </div>
  )
}
