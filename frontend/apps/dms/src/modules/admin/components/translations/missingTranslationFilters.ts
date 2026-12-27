import { type BrowserFilterValue, type FilterFieldDef, type FilterPredicate, filterRowsInBrowser } from '@nexotec/ui-kit'
import type { MissingTranslationRead } from '../../../../api/types'
import { SUPPORTED_LANGUAGES } from '../../../../i18n'
import { wallClockIn } from '../../../../shared/format'

/** KAN-1207 (UIR-04): every column of the missing-key log filters (Anto, 2026-10-26), keyed by its column id, with
 * only the conditions `filterMissingTranslations` applies — the key as text, the language as a choice, the reports as
 * a count, the first and the last report by «ab» / «bis». */
export function buildMissingTranslationFilterFields(t: (key: string) => string): FilterFieldDef[] {
  return [
    { id: 'key', label: t('translations.missing.columns.key'), type: 'text', conditions: ['contains', 'equals', 'notEquals'] },
    {
      id: 'language',
      label: t('translations.missing.columns.language'),
      type: 'select',
      conditions: ['is', 'isNot'],
      options: SUPPORTED_LANGUAGES.map((language) => ({ value: language, label: t(`translations.languages.${language}`) })),
    },
    { id: 'count', label: t('translations.missing.columns.count'), type: 'number', numberFormat: 'grouped', conditions: ['equals', 'atLeast', 'atMost'] },
    { id: 'first', label: t('translations.missing.columns.first'), type: 'date', conditions: ['onOrAfter', 'onOrBefore'] },
    { id: 'last', label: t('translations.missing.columns.last'), type: 'date', conditions: ['onOrAfter', 'onOrBefore'] },
  ]
}

/** An instant's calendar day in Europe/Zurich, the day its cell shows (ADR-389). */
function zurichDay(value: string | null | undefined): string | null {
  return value ? wallClockIn(value, 'Europe/Zurich').date : null
}

/** The log is read in one page (the latest reports, KAN-709) and sorted in the browser, so it filters there too
 * (ADR-338): each field reads what its cell shows, the two report times by their day in Europe/Zurich.
 * `architecture/grid-filters-are-applied.test.ts` runs every offered field and condition through it. */
export function filterMissingTranslations(
  rows: readonly MissingTranslationRead[],
  predicates: FilterPredicate[],
  fields: FilterFieldDef[],
  locale?: string,
): MissingTranslationRead[] {
  const read: Record<string, (item: MissingTranslationRead) => BrowserFilterValue> = {
    key: (item) => item.key,
    language: (item) => item.language,
    count: (item) => item.reportCount,
    first: (item) => zurichDay(item.firstReportedAt),
    last: (item) => zurichDay(item.lastReportedAt),
  }
  const offered = new Set(fields.map((field) => field.id))
  const valueOf = (item: MissingTranslationRead, fieldId: string): BrowserFilterValue => (offered.has(fieldId) && read[fieldId] ? read[fieldId](item) : undefined)
  return filterRowsInBrowser(rows, predicates, valueOf, locale)
}
