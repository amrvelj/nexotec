import { type BrowserFilterValue, type FilterFieldDef, type FilterPredicate, filterRowsInBrowser } from '@nexotec/ui-kit'
import type { StandardTextSeedGroup } from '../../../../api/types'
import { SUPPORTED_LANGUAGES } from '../../../../i18n'
import { TEXT_CATEGORY_VALUES } from '../../userOptions'
import { wallClockIn } from '../../../../shared/format'
import { STANDARD_TEXT_APPLIES_TO, STANDARD_TEXT_SLOTS } from '../standardTexts/standardTextFilters'

/** The latest change to any language of the seed. */
export function seedLastChanged(group: StandardTextSeedGroup): string | null {
  const stamps = SUPPORTED_LANGUAGES.map((language) => group[language]?.updatedAt).filter((stamp): stamp is string => Boolean(stamp))
  return stamps.length > 0 ? stamps.reduce((latest, stamp) => (stamp > latest ? stamp : latest)) : null
}

/** «Verwendung» as its cell shows it: category · use · position, in the UI language. */
export function seedTarget(t: (key: string) => string, group: Pick<StandardTextSeedGroup, 'category' | 'appliesTo' | 'slot'>): string {
  return `${t(`standardTexts.category.${group.category}`)} · ${t(`standardTexts.appliesTo.${group.appliesTo}`)} · ${t(`standardTexts.slot.${group.slot}`)}`
}

/** KAN-1207 (UIR-04): every column of the standard-text templates filters (Anto, 2026-10-26), keyed by its column id,
 * with only the conditions `filterStandardTextSeeds` applies — the code, «Verwendung» and the four languages' titles as
 * text; the category (the old picker), the use and the position as a choice; «Zuletzt geändert» by «ab» / «bis». */
export function buildStandardTextSeedFilterFields(t: (key: string) => string): FilterFieldDef[] {
  const text = (id: string, label: string): FilterFieldDef => ({ id, label, type: 'text', conditions: ['contains', 'equals', 'notEquals'] })
  const choice = (id: string, values: readonly string[], labelOf: (value: string) => string): FilterFieldDef => ({
    id, label: t(`translations.seeds.columns.${id}`), type: 'select', conditions: ['is', 'isNot'],
    options: values.map((value) => ({ value, label: labelOf(value) })),
  })
  return [
    text('code', t('translations.seeds.columns.code')),
    text('target', t('translations.seeds.columns.target')),
    choice('category', TEXT_CATEGORY_VALUES, (value) => t(`standardTexts.category.${value}`)),
    choice('appliesTo', STANDARD_TEXT_APPLIES_TO, (value) => t(`standardTexts.appliesTo.${value}`)),
    choice('slot', STANDARD_TEXT_SLOTS, (value) => t(`standardTexts.slot.${value}`)),
    ...SUPPORTED_LANGUAGES.map((language) => text(language, t(`translations.languages.${language}`))),
    { id: 'updatedAt', label: t('translations.columns.updatedAt'), type: 'date', conditions: ['onOrAfter', 'onOrBefore'] },
  ]
}

/** The seed library is read whole and sorted in the browser (KAN-516), so it filters there too (ADR-338): each field
 * reads what its cell shows — a language its seed's title, «Verwendung» in the UI language — and «Zuletzt geändert» by
 * its calendar day in Europe/Zurich (ADR-389). `architecture/grid-filters-are-applied.test.ts` runs every offered field
 * and condition through it. */
export function filterStandardTextSeeds(
  rows: readonly StandardTextSeedGroup[],
  predicates: FilterPredicate[],
  fields: FilterFieldDef[],
  t: (key: string) => string,
  locale?: string,
): StandardTextSeedGroup[] {
  const read: Record<string, (group: StandardTextSeedGroup) => BrowserFilterValue> = {
    code: (group) => group.code,
    target: (group) => seedTarget(t, group),
    category: (group) => group.category,
    appliesTo: (group) => group.appliesTo,
    slot: (group) => group.slot,
    updatedAt: (group) => {
      const stamp = seedLastChanged(group)
      return stamp ? wallClockIn(stamp, 'Europe/Zurich').date : null
    },
    ...Object.fromEntries(SUPPORTED_LANGUAGES.map((language) => [language, (group: StandardTextSeedGroup) => group[language]?.title ?? null])),
  }
  const offered = new Set(fields.map((field) => field.id))
  const valueOf = (group: StandardTextSeedGroup, fieldId: string): BrowserFilterValue => (offered.has(fieldId) && read[fieldId] ? read[fieldId](group) : undefined)
  return filterRowsInBrowser(rows, predicates, valueOf, locale)
}
