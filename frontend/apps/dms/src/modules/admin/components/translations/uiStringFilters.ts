import { type BrowserFilterValue, type FilterFieldDef, type FilterPredicate, filterRowsInBrowser } from '@nexotec/ui-kit'
import type { UiTranslationKeyRead } from '../../../../api/types'
import { SUPPORTED_LANGUAGES } from '../../../../i18n'
import { wallClockIn } from '../../../../shared/format'

/** The key as the grid shows it: `namespace.key`. */
export function keyPath(item: { namespace: string; key: string }): string {
  return `${item.namespace}.${item.key}`
}

/** The latest change to any language of the key. */
export function lastChanged(item: UiTranslationKeyRead): string | null {
  const stamps = SUPPORTED_LANGUAGES.map((language) => item[language]?.updatedAt).filter((stamp): stamp is string => Boolean(stamp))
  return stamps.length > 0 ? stamps.reduce((latest, stamp) => (stamp > latest ? stamp : latest)) : null
}

/** A key some language of which holds a platform value — what the endpoint's `edited` keeps. */
export function isEdited(item: UiTranslationKeyRead): boolean {
  return SUPPORTED_LANGUAGES.some((language) => item[language]?.source === 'platform')
}

/** KAN-1207 (UIR-04): every column of the UI strings filters (Anto, 2026-10-26), keyed by its column id, plus
 * «Bearbeitet» (the old «nur bearbeitete» switch): the key and the four languages as text, the area as a choice
 * of the namespaces served, «Zuletzt geändert» by «ab» / «bis». `filterUiStrings` applies every one of them in the
 * browser, over the whole result (ADR-430). */
export function buildUiStringFilterFields(t: (key: string) => string, namespaces: readonly string[]): FilterFieldDef[] {
  const text = (id: string, label: string): FilterFieldDef => ({ id, label, type: 'text', conditions: ['contains', 'equals', 'notEquals'] })
  return [
    text('key', t('translations.columns.key')),
    {
      id: 'namespace',
      label: t('translations.columns.namespace'),
      type: 'select',
      conditions: ['is', 'isNot'],
      options: namespaces.map((ns) => ({ value: ns, label: ns })),
    },
    ...SUPPORTED_LANGUAGES.map((language) => text(language, t(`translations.languages.${language}`))),
    {
      id: 'edited',
      label: t('translations.columns.edited'),
      type: 'select',
      conditions: ['is', 'isNot'],
      options: [
        { value: 'yes', label: t('common.yes') },
        { value: 'no', label: t('common.no') },
      ],
    },
    { id: 'updatedAt', label: t('translations.columns.updatedAt'), type: 'date', conditions: ['onOrAfter', 'onOrBefore'] },
  ]
}

/** ADR-430: the UI strings are paged by the server, which filters only the area and «bearbeitet», and sorted in the
 * browser over every page; a filter is applied the same way — while one is set the grid loads every page (the
 * search narrows them) and this function narrows the whole result, each field reading what its cell shows,
 * «Zuletzt geändert» by its calendar day in Europe/Zurich (ADR-389). The area and «bearbeitet» are sent to the
 * server too, so it pages less; this function stays the authority. `architecture/grid-filters-are-applied.test.ts`
 * runs every offered field and condition through it. */
export function filterUiStrings(
  rows: readonly UiTranslationKeyRead[],
  predicates: FilterPredicate[],
  fields: FilterFieldDef[],
  locale?: string,
): UiTranslationKeyRead[] {
  const read: Record<string, (item: UiTranslationKeyRead) => BrowserFilterValue> = {
    key: keyPath,
    namespace: (item) => item.namespace,
    edited: (item) => (isEdited(item) ? 'yes' : 'no'),
    updatedAt: (item) => {
      const stamp = lastChanged(item)
      return stamp ? wallClockIn(stamp, 'Europe/Zurich').date : null
    },
    ...Object.fromEntries(SUPPORTED_LANGUAGES.map((language) => [language, (item: UiTranslationKeyRead) => item[language]?.value ?? null])),
  }
  const offered = new Set(fields.map((field) => field.id))
  const valueOf = (item: UiTranslationKeyRead, fieldId: string): BrowserFilterValue => (offered.has(fieldId) && read[fieldId] ? read[fieldId](item) : undefined)
  return filterRowsInBrowser(rows, predicates, valueOf, locale)
}

/** What the server can narrow first, exactly, from the predicates: the area it equals, and «bearbeitet» is «ja» —
 * the latter only without a search, since the endpoint asks both of one language's row (a key matching the search in
 * German and edited in French would be lost); with one, the browser alone applies «Bearbeitet». */
export function serverNarrowing(predicates: FilterPredicate[], searching: boolean): { namespace: string | null; edited: boolean } {
  const namespace = predicates.find((p) => p.fieldId === 'namespace' && p.condition === 'is' && typeof p.value === 'string')
  const edited = predicates.find((p) => p.fieldId === 'edited')
  return {
    namespace: namespace ? (namespace.value as string) : null,
    edited: !searching && Boolean(edited && ((edited.condition === 'is' && edited.value === 'yes') || (edited.condition === 'isNot' && edited.value === 'no'))),
  }
}
