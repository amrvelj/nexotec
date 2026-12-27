import { type BrowserFilterValue, type FilterFieldDef, type FilterPredicate, filterRowsInBrowser } from '@nexotec/ui-kit'
import type { StandardTextAppliesTo, StandardTextSlot } from '../../../../api/types'
import type { SupportedLanguage } from '../../../../i18n'
import { wallClockIn } from '../../../../shared/format'
import { TEXT_LANGUAGES, effective, entryKind, entryTitle, type EntryKind, type TextEntry } from './standardTextModel'

// Every value of the two enums, held complete by the compiler: a new use or position is offered as soon as the API has it.
const APPLIES_TO_SET: Record<StandardTextAppliesTo, true> = {
  offer: true, contract: true, order_confirmation: true, invoice: true, appointment_reminder: true, vehicle_ready: true, workshop_order: true, customer_note: true,
}
const SLOTS_SET: Record<StandardTextSlot, true> = {
  header: true, intro: true, body: true, footer: true, terms: true, closing: true, warranty: true, payment: true, title_retention: true, general_terms: true,
}
const KINDS: EntryKind[] = ['template', 'adapted', 'own']
/** Every use and every position a standard text can have, in the API's order. */
export const STANDARD_TEXT_APPLIES_TO = Object.keys(APPLIES_TO_SET) as StandardTextAppliesTo[]
export const STANDARD_TEXT_SLOTS = Object.keys(SLOTS_SET) as StandardTextSlot[]

/** The latest change to any language of the entry — the Betrieb's row where it has one, else the seed's. */
export function lastChanged(entry: TextEntry): string | null {
  const stamps = TEXT_LANGUAGES.map((language) => effective(entry, language)?.updatedAt).filter((stamp): stamp is string => Boolean(stamp))
  return stamps.length > 0 ? stamps.reduce((latest, stamp) => (stamp > latest ? stamp : latest)) : null
}

/** How many languages the entry has a text in — what the «Sprachen» cell shows as badges, and sorts by. Counted
 * over the languages the entry holds (`groupTexts` gives it the four), so the filter guard can hand it any count. */
export function languageCount(entry: TextEntry): number {
  return Object.values(entry.languages).filter((version) => (version.own ?? version.seed) !== null).length
}

/** KAN-1207 (UIR-04): every column of the standard texts filters (Anto, 2026-10-26), keyed by its column id, with
 * only the conditions `filterStandardTexts` applies — the title and the code as text; use, position, origin and
 * «Standard» as a choice; the languages as a count; «Zuletzt geändert» by «ab» / «bis». */
export function buildStandardTextFilterFields(t: (key: string) => string): FilterFieldDef[] {
  const text = (id: string): FilterFieldDef => ({ id, label: t(`standardTexts.columns.${id}`), type: 'text', conditions: ['contains', 'equals', 'notEquals'] })
  const choice = (id: string, options: { value: string; label: string }[]): FilterFieldDef => ({
    id, label: t(`standardTexts.columns.${id}`), type: 'select', conditions: ['is', 'isNot'], options,
  })
  return [
    text('title'),
    text('code'),
    choice('appliesTo', STANDARD_TEXT_APPLIES_TO.map((value) => ({ value, label: t(`standardTexts.appliesTo.${value}`) }))),
    choice('slot', STANDARD_TEXT_SLOTS.map((value) => ({ value, label: t(`standardTexts.slot.${value}`) }))),
    choice('source', KINDS.map((value) => ({ value, label: t(`standardTexts.badge.${value}`) }))),
    { id: 'languages', label: t('standardTexts.columns.languages'), type: 'number', numberFormat: 'ungrouped', conditions: ['equals', 'atLeast', 'atMost'] },
    choice('default', [
      { value: 'yes', label: t('common.yes') },
      { value: 'no', label: t('common.no') },
    ]),
    { id: 'updatedAt', label: t('standardTexts.columns.updatedAt'), type: 'date', conditions: ['onOrAfter', 'onOrBefore'] },
  ]
}

/** The standard texts are read whole and sorted in the browser (KAN-516), so they filter there too (ADR-338): each
 * field reads what its cell shows in the UI language — the title, «Standard» — and «Zuletzt geändert» by its calendar
 * day in Europe/Zurich (ADR-389). `architecture/grid-filters-are-applied.test.ts` runs every offered field and
 * condition through it. */
export function filterStandardTexts(
  rows: readonly TextEntry[],
  predicates: FilterPredicate[],
  fields: FilterFieldDef[],
  uiLanguage: SupportedLanguage,
  locale?: string,
): TextEntry[] {
  const read: Record<string, (entry: TextEntry) => BrowserFilterValue> = {
    title: (entry) => entryTitle(entry, uiLanguage),
    code: (entry) => entry.code,
    appliesTo: (entry) => entry.appliesTo,
    slot: (entry) => entry.slot,
    source: (entry) => entryKind(entry),
    // An entry exists only for a text in some language; none counted is no value, which a bound drops.
    languages: (entry) => languageCount(entry) || null,
    default: (entry) => (effective(entry, uiLanguage)?.isDefault ? 'yes' : 'no'),
    updatedAt: (entry) => {
      const stamp = lastChanged(entry)
      return stamp ? wallClockIn(stamp, 'Europe/Zurich').date : null
    },
  }
  const offered = new Set(fields.map((field) => field.id))
  const valueOf = (entry: TextEntry, fieldId: string): BrowserFilterValue => (offered.has(fieldId) && read[fieldId] ? read[fieldId](entry) : undefined)
  return filterRowsInBrowser(rows, predicates, valueOf, locale)
}
