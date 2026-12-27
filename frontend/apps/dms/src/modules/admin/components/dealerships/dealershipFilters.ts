import { type BrowserFilterValue, type FilterFieldDef, type FilterPredicate, filterRowsInBrowser } from '@nexotec/ui-kit'
import type { DealershipRead } from '../../../../api/types'
import { wallClockIn } from '../../../../shared/format'

type DealershipStatus = DealershipRead['status']

// The lifecycle's order, every value held complete by the compiler. «Status» sorts in it.
const STATUS_SET: Record<DealershipStatus, true> = { pending_onboarding: true, active: true, suspended: true, offboarded: true }
export const DEALERSHIP_STATUSES = Object.keys(STATUS_SET) as DealershipStatus[]

/** A Betrieb as everyone calls it: its trade name, else its legal one. */
export const dealershipName = (row: DealershipRead) => row.tradeName || row.legalName
export const dealershipPlace = (row: DealershipRead) => [row.address.postalCode, row.address.locality].filter(Boolean).join(' ')

/** KAN-914: every column of «Alle Betriebe» filters, keyed by its column id, with the conditions `filterDealerships` applies. */
export function buildDealershipFilterFields(t: (key: string) => string): FilterFieldDef[] {
  const label = (id: string) => t(`allDealerships.columns.${id}`)
  const text = (id: string): FilterFieldDef => ({ id, label: label(id), type: 'text', conditions: ['contains', 'equals', 'notEquals'] })
  return [
    text('name'),
    text('legalName'),
    text('place'),
    text('uid'),
    {
      id: 'status', label: label('status'), type: 'select', conditions: ['is', 'isNot'], sortsByRank: true,
      options: DEALERSHIP_STATUSES.map((value) => ({ value, label: t(`offboarding.status.${value}`) })),
    },
    { id: 'createdAt', label: label('createdAt'), type: 'date', conditions: ['onOrAfter', 'onOrBefore'] },
  ]
}

/** The list is read whole and sorted in the browser (ADR-158), so it filters there too (ADR-338), each field by
 * what its cell shows. `architecture/grid-filters-are-applied.test.ts` runs every offered field and condition through it. */
export function filterDealerships(rows: readonly DealershipRead[], predicates: FilterPredicate[], fields: FilterFieldDef[], locale?: string): DealershipRead[] {
  const read: Record<string, (row: DealershipRead) => BrowserFilterValue> = {
    name: dealershipName,
    legalName: (row) => row.legalName,
    place: (row) => dealershipPlace(row) || null,
    uid: (row) => row.uid,
    status: (row) => row.status,
    createdAt: (row) => wallClockIn(row.createdAt, 'Europe/Zurich').date,
  }
  const offered = new Set(fields.map((field) => field.id))
  const valueOf = (row: DealershipRead, fieldId: string): BrowserFilterValue => (offered.has(fieldId) && read[fieldId] ? read[fieldId](row) : undefined)
  return filterRowsInBrowser(rows, predicates, valueOf, locale)
}

/** What was typed, in a Betrieb's names, place or UID — without case. */
export function searchDealerships(rows: readonly DealershipRead[], query: string): readonly DealershipRead[] {
  const wanted = query.trim().toLowerCase()
  if (wanted === '') return rows
  return rows.filter((row) => [row.tradeName, row.legalName, dealershipPlace(row), row.uid].some((text) => text?.toLowerCase().includes(wanted)))
}
