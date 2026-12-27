import { type BrowserFilterValue, type FilterFieldDef, type FilterPredicate, filterRowsInBrowser } from '@nexotec/ui-kit'
import type { PlatformStaffEntry } from '../../../../api/types'
import { USER_STATUS_VALUES, userStatusLabel } from '../../userOptions'

type Translate = (key: string, options?: Record<string, unknown>) => string

export const staffFullName = (entry: PlatformStaffEntry) => `${entry.firstName} ${entry.lastName}`.trim()

/** The order «Status» sorts in: the lifecycle's, never the stored code's alphabet (`ui-grid-filters.md`). */
export function staffStatusRank(status: PlatformStaffEntry['status']): number {
  return USER_STATUS_VALUES.indexOf(status)
}

/** What the «Konto» cell names: Nexotec for an account in the platform tenant, else the Betrieb it is still homed in
 * (the cell's badge reads «Im Betrieb … – noch zu verschieben» around that name). */
export function staffHome(t: Translate, entry: PlatformStaffEntry): string {
  return entry.inPlatformTenant ? t('supportSessions.staff.home.platform') : entry.homeDealershipName
}

/** The order «Konto» sorts in: Nexotec's own accounts first, then the legacy holders by their Betrieb. */
export function staffHomeSortValue(entry: PlatformStaffEntry): string {
  return entry.inPlatformTenant ? '0' : `1 ${entry.homeDealershipName}`
}

/** KAN-1207 (UIR-04): every column of the staff list filters (Anto, 2026-10-26), keyed by its column id, with only
 * the conditions `filterStaff` applies — the name and the address as text, the account by a part of what its cell
 * shows («Nexotec» or a Betrieb's name); the status, the second factor and a running support session as a choice of
 * what their cells show, each sorted by rank, so the editor says «Aufsteigend»/«Absteigend» (ADR-397). */
export function buildStaffFilterFields(t: Translate): FilterFieldDef[] {
  const label = (id: string) => t(`supportSessions.staff.columns.${id}`)
  const text = (id: string): FilterFieldDef => ({ id, label: label(id), type: 'text', conditions: ['contains', 'equals', 'notEquals'] })
  const choice = (id: string, options: { value: string; label: string }[]): FilterFieldDef => ({
    id, label: label(id), type: 'select', conditions: ['is', 'isNot'], options, sortsByRank: true,
  })
  // A legacy holder's cell is a sentence around the Betrieb's name: «enthält» finds Nexotec or the Betrieb; «ist» could
  // never match what the cell shows, so it is not offered.
  const homeField: FilterFieldDef = { id: 'home', label: label('home'), type: 'text', conditions: ['contains'] }
  return [
    text('name'),
    text('email'),
    choice('status', USER_STATUS_VALUES.map((value) => ({ value, label: userStatusLabel(t, value) }))),
    homeField,
    choice('mfa', [
      { value: 'yes', label: t('supportSessions.staff.mfa.yes') },
      { value: 'no', label: t('supportSessions.staff.mfa.no') },
    ]),
    choice('session', [
      { value: 'running', label: t('supportSessions.staff.session.running') },
      { value: 'none', label: t('supportSessions.staff.filters.sessionNone') },
    ]),
  ]
}

/** The staff list is read whole and sorted in the browser (ADR-158), so it filters there too (ADR-338): each field
 * reads what its cell shows. `architecture/grid-filters-are-applied.test.ts` runs every offered field and condition
 * through it. */
export function filterStaff(
  rows: readonly PlatformStaffEntry[],
  predicates: FilterPredicate[],
  fields: FilterFieldDef[],
  t: Translate,
  locale?: string,
): PlatformStaffEntry[] {
  const read: Record<string, (row: PlatformStaffEntry) => BrowserFilterValue> = {
    name: (row) => staffFullName(row) || null,
    email: (row) => row.email || null,
    status: (row) => row.status,
    home: (row) => staffHome(t, row) || null,
    mfa: (row) => (row.mfaEnrolled ? 'yes' : 'no'),
    session: (row) => (row.runningSupportSessionId ? 'running' : 'none'),
  }
  const offered = new Set(fields.map((field) => field.id))
  const valueOf = (row: PlatformStaffEntry, fieldId: string): BrowserFilterValue => (offered.has(fieldId) && read[fieldId] ? read[fieldId](row) : undefined)
  return filterRowsInBrowser(rows, predicates, valueOf, locale)
}
