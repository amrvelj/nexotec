import { type BrowserFilterValue, type FilterFieldDef, type FilterPredicate, filterRowsInBrowser } from '@nexotec/ui-kit'
import type { ReferenceValueRead } from '../../api/types'
import { wallClockIn } from '../../shared/format'
import { DEFAULT_REFERENCE_LIST, isReferenceListCode, type ReferenceListCode } from './referenceLists'

export const LANGUAGE_FIELDS = ['labelDe', 'labelFr', 'labelIt', 'labelEn'] as const
export type LanguageField = (typeof LANGUAGE_FIELDS)[number]

/**
 * The set of language fields that are missing on a row.
 *
 * "A missing language is a ROW ERROR, shown on the row — not a silent
 * empty cell" (ticket / UI spec Screen Inventory). The API model makes
 * every `label_*` NOT NULL and rejects a blank on create/update, so this
 * fires only defensively — a `GET` that ever returns a blank (data drift,
 * a future schema change making a label optional) is flagged loudly here
 * instead of rendering as an empty cell.
 */
export function referenceRowLanguageErrors(row: ReferenceValueRead): Set<LanguageField> {
  const missing = new Set<LanguageField>()
  for (const field of LANGUAGE_FIELDS) {
    const value = row[field]
    if (typeof value !== 'string' || value.trim() === '') missing.add(field)
  }
  return missing
}

export interface ReferenceView {
  list: ReferenceListCode
  query: string
}

/**
 * The screen's shareable state, read back out of the URL — ADR-056, "a
 * pasted URL reproduces the view". An unknown or absent `list` falls back
 * to the default rather than 404-ing the whole screen.
 */
export function deriveReferenceView(params: URLSearchParams): ReferenceView {
  const listParam = params.get('list')
  return {
    list: isReferenceListCode(listParam) ? listParam : DEFAULT_REFERENCE_LIST,
    query: params.get('q') ?? '',
  }
}

/** Client-side filter for the reference-list table: value code or any of
 * the four labels contains the query (case-insensitive). */
export function referenceRowMatchesQuery(row: ReferenceValueRead, rawQuery: string): boolean {
  const q = rawQuery.trim().toLowerCase()
  if (!q) return true
  if (row.valueCode.toLowerCase().includes(q)) return true
  return LANGUAGE_FIELDS.some((field) => {
    const value = row[field]
    return typeof value === 'string' && value.toLowerCase().includes(q)
  })
}

/** KAN-1207 (UIR-04): every column of a reference list filters (Anto, 2026-10-26), keyed by its column id,
 * with only the conditions `filterReferenceValues` applies — the code and the four labels as text, the status
 * (complete or a language missing) and «Aktiv» as a choice, the order as a number, the two stamps by «ab» /
 * «bis». `languageName` names a language field as its column does (each language in itself, KAN-343). */
export function buildReferenceFilterFields(t: (key: string) => string, languageName: (field: LanguageField) => string): FilterFieldDef[] {
  const text = (id: string, label: string): FilterFieldDef => ({ id, label, type: 'text', conditions: ['contains', 'equals', 'notEquals'] })
  return [
    text('code', t('referenceData.columns.code')),
    ...LANGUAGE_FIELDS.map((field) => text(field, languageName(field))),
    {
      id: 'status',
      label: t('referenceData.columns.status'),
      type: 'select',
      conditions: ['is', 'isNot'],
      options: [
        { value: 'complete', label: t('referenceData.complete') },
        { value: 'missing', label: t('referenceData.missingShort') },
      ],
    },
    {
      id: 'active',
      label: t('referenceData.columns.active'),
      type: 'select',
      conditions: ['is', 'isNot'],
      options: [
        { value: 'yes', label: t('common.yes') },
        { value: 'no', label: t('common.no') },
      ],
    },
    { id: 'sortOrder', label: t('referenceData.columns.sortOrder'), type: 'number', numberFormat: 'ungrouped', conditions: ['equals', 'atLeast', 'atMost'] },
    { id: 'createdAt', label: t('referenceData.columns.createdAt'), type: 'date', conditions: ['onOrAfter', 'onOrBefore'] },
    { id: 'updatedAt', label: t('referenceData.columns.updatedAt'), type: 'date', conditions: ['onOrAfter', 'onOrBefore'] },
  ]
}

/** An instant's calendar day in Europe/Zurich (`YYYY-MM-DD`), the day its cell shows — what the kit's day
 * bounds compare. */
function zurichDay(value: string | null | undefined): string | null {
  return value ? wallClockIn(value, 'Europe/Zurich').date : null
}

/** A reference list is read whole and sorted in the browser (KAN-516), so it filters there too (ADR-338):
 * the predicates `offeredPredicates` kept, applied by the kit's `filterRowsInBrowser`.
 * `architecture/grid-filters-are-applied.test.ts` runs every offered field and condition through it. */
export function filterReferenceValues(
  rows: readonly ReferenceValueRead[],
  predicates: FilterPredicate[],
  fields: FilterFieldDef[],
  locale?: string,
): ReferenceValueRead[] {
  const read: Record<string, (row: ReferenceValueRead) => BrowserFilterValue> = {
    code: (r) => r.valueCode,
    labelDe: (r) => r.labelDe,
    labelFr: (r) => r.labelFr,
    labelIt: (r) => r.labelIt,
    labelEn: (r) => r.labelEn,
    status: (r) => (referenceRowLanguageErrors(r).size > 0 ? 'missing' : 'complete'),
    active: (r) => (r.active ? 'yes' : 'no'),
    sortOrder: (r) => r.sortOrder,
    createdAt: (r) => zurichDay(r.createdAt),
    updatedAt: (r) => zurichDay(r.updatedAt),
  }
  const offered = new Set(fields.map((field) => field.id))
  const valueOf = (row: ReferenceValueRead, fieldId: string): BrowserFilterValue => (offered.has(fieldId) && read[fieldId] ? read[fieldId](row) : undefined)
  return filterRowsInBrowser(rows, predicates, valueOf, locale)
}
