import { type BrowserFilterValue, type FilterFieldDef, type FilterPredicate, filterRowsInBrowser } from '@nexotec/ui-kit'
import type { LedgerEntryRead } from '../../../../api/types'
import { wallClockIn } from '../../../../shared/format'
import { LEDGER_CATEGORIES, translatedLedgerCategoryLabel } from '../../stockOptions'

type Translate = (key: string, options?: Record<string, unknown>) => string

/** What an entry does to the result: a revenue adds its amount, a cost takes it away. A counter-entry carries the
 * negated amount (KAN-146: the storno of a purchase books `einstandspreis` at −24'500), so it moves the result the
 * other way. */
export function effectOnResult(entry: LedgerEntryRead): number {
  const amount = Number(entry.amount)
  return entry.direction === 'revenue' ? amount : -amount
}

/** KAN-1207 (UIR-04): every column of the Wagenbuch filters (Anto, 2026-10-26), keyed by its column id, with only the
 * conditions `filterWagenbuch` applies — the date «ab» / «bis» a day (ADR-389), the category and the source as a choice
 * of what their cells show, the amount as the signed effect the cell shows, in francs (`ChfInput`, `ui-formats.md`).
 * A reader whose amounts are withheld (KAN-872) is not offered «Betrag»: a withheld figure neither sorts nor filters
 * (ADR-370), as on the server's grids; a stored «Betrag» predicate is then dropped (ADR-102). */
export function buildWagenbuchFilterFields(t: Translate, { amountsShown = true }: { amountsShown?: boolean } = {}): FilterFieldDef[] {
  const label = (id: string) => t(`stockDetail.wagenbuch.columns.${id}`)
  return [
    { id: 'occurredAt', label: label('occurredAt'), type: 'date', conditions: ['onOrAfter', 'onOrBefore'] },
    {
      id: 'category', label: label('category'), type: 'select', conditions: ['is', 'isNot'],
      options: LEDGER_CATEGORIES.map((value) => ({ value, label: translatedLedgerCategoryLabel(t, value) })),
    },
    ...(amountsShown
      ? [{ id: 'amount', label: label('amount'), type: 'number', numberFormat: 'chf', conditions: ['equals', 'atLeast', 'atMost'] } satisfies FilterFieldDef]
      : []),
    {
      id: 'source', label: label('source'), type: 'select', conditions: ['is', 'isNot'],
      options: [
        { value: 'auto', label: t('stockDetail.wagenbuch.auto') },
        { value: 'manual', label: t('stockDetail.wagenbuch.manual') },
      ],
    },
  ]
}

/** The Wagenbuch is read whole and sorted in the browser (ADR-158), so it filters there too (ADR-338): each field
 * reads what its cell shows — the day in Zurich, the category, the signed effect on the result (a withheld amount,
 * KAN-872, has none), the source. `architecture/grid-filters-are-applied.test.ts` runs every offered field and
 * condition through it. */
export function filterWagenbuch(
  rows: readonly LedgerEntryRead[],
  predicates: FilterPredicate[],
  fields: FilterFieldDef[],
  locale?: string,
): LedgerEntryRead[] {
  const read: Record<string, (row: LedgerEntryRead) => BrowserFilterValue> = {
    occurredAt: (row) => (row.occurredAt ? wallClockIn(row.occurredAt, 'Europe/Zurich').date : null),
    category: (row) => row.category,
    amount: (row) => (row.amount == null ? null : effectOnResult(row)),
    source: (row) => (row.isAuto ? 'auto' : 'manual'),
  }
  const offered = new Set(fields.map((field) => field.id))
  const valueOf = (row: LedgerEntryRead, fieldId: string): BrowserFilterValue => (offered.has(fieldId) && read[fieldId] ? read[fieldId](row) : undefined)
  return filterRowsInBrowser(rows, predicates, valueOf, locale)
}
