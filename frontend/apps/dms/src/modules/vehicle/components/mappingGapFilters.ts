import { type BrowserFilterValue, type FilterFieldDef, type FilterPredicate, filterRowsInBrowser } from '@nexotec/ui-kit'
import type { MappingGapRead } from '../../../api/types'
import { wallClockIn } from '../../../utils/format'

/** The column ids and their label keys under `mappingGaps.columns` («Zuletzt gesehen» predates the id). */
const LABEL_KEY: Record<string, string> = {
  provider: 'provider',
  vehicleKind: 'vehicleKind',
  codeGroup: 'codeGroup',
  providerCode: 'providerCode',
  occurrences: 'occurrences',
  lastSeenAt: 'lastSeen',
}

/** KAN-1207 (UIR-04): every column of the mapping-gap queue filters (Anto, 2026-10-26), keyed by its column id, with
 * only the conditions `filterMappingGaps` applies — the four codes as text, the count as a whole number, the last
 * sighting by «ab» / «bis». The «Zuordnen» column is an action, not a value. */
export function buildMappingGapFilterFields(t: (key: string) => string): FilterFieldDef[] {
  const label = (id: string) => t(`mappingGaps.columns.${LABEL_KEY[id]}`)
  const text = (id: string): FilterFieldDef => ({ id, label: label(id), type: 'text', conditions: ['contains', 'equals', 'notEquals'] })
  return [
    text('provider'),
    text('vehicleKind'),
    text('codeGroup'),
    text('providerCode'),
    { id: 'occurrences', label: label('occurrences'), type: 'number', conditions: ['atLeast', 'atMost', 'between'], numberFormat: 'grouped' },
    { id: 'lastSeenAt', label: label('lastSeenAt'), type: 'date', conditions: ['onOrAfter', 'onOrBefore'] },
  ]
}

/** An instant's calendar day in Europe/Zurich (ADR-389). */
function zurichDay(value: string | null | undefined): string | null {
  return value ? wallClockIn(value, 'Europe/Zurich').date : null
}

/** The queue is paged and sorts in the browser over every page, so it filters there too (ADR-430): while a search,
 * a filter or a sort is set the remaining pages load and this narrows the whole result — the endpoint narrows only
 * to the open gaps, which the queue always asks for. Each field reads what its cell shows, the last sighting by its
 * day in Europe/Zurich. `architecture/grid-filters-are-applied.test.ts` runs every offered field and condition
 * through it. */
export function filterMappingGaps(
  rows: readonly MappingGapRead[],
  predicates: FilterPredicate[],
  fields: FilterFieldDef[],
  locale?: string,
): MappingGapRead[] {
  const read: Record<string, (gap: MappingGapRead) => BrowserFilterValue> = {
    provider: (gap) => gap.provider,
    vehicleKind: (gap) => gap.vehicleKind,
    codeGroup: (gap) => gap.codeGroup,
    providerCode: (gap) => gap.providerCode,
    occurrences: (gap) => gap.occurrences,
    lastSeenAt: (gap) => zurichDay(gap.lastSeenAt),
  }
  const offered = new Set(fields.map((field) => field.id))
  const valueOf = (gap: MappingGapRead, fieldId: string): BrowserFilterValue => (offered.has(fieldId) && read[fieldId] ? read[fieldId](gap) : undefined)
  return filterRowsInBrowser(rows, predicates, valueOf, locale)
}

/** The search over the codes, case ignored: the provider and its code, as before, and now the code group and the
 * vehicle kind too. */
export function searchMappingGaps(rows: readonly MappingGapRead[], query: string): readonly MappingGapRead[] {
  const needle = query.trim().toLocaleLowerCase()
  if (!needle) return rows
  return rows.filter((gap) =>
    [gap.provider, gap.providerCode, gap.codeGroup, gap.vehicleKind].some((value) => value.toLocaleLowerCase().includes(needle)),
  )
}
