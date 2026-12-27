import { type BrowserFilterValue, type FilterFieldDef, type FilterPredicate, filterRowsInBrowser } from '@nexotec/ui-kit'
import type { RecoveryUserRead } from '../../../../api/types'
import { USER_STATUS_VALUES, userDisplayName, userStatusLabel } from '../../userOptions'

type Translate = (key: string, options?: Record<string, unknown>) => string

/** What the «Rollen» cell shows: the manager's badge, staff's, both badges, or none — one value a row is filtered
 * and sorted by (a legacy staff account homed in a Betrieb may also be its manager). */
export function recoveryRole(row: RecoveryUserRead): 'manager' | 'staff' | 'both' | 'none' {
  if (row.isPlatformStaff && row.isDealerManager) return 'both'
  if (row.isPlatformStaff) return 'staff'
  if (row.isDealerManager) return 'manager'
  return 'none'
}

/** The order «Rollen» sorts in: none, manager, staff, both. */
export const RECOVERY_ROLE_RANK: Record<ReturnType<typeof recoveryRole>, number> = { none: 0, manager: 1, staff: 2, both: 3 }

/** The order «Status» sorts in: the lifecycle's, never the stored code's alphabet (`ui-grid-filters.md`). */
export function recoveryStatusRank(status: RecoveryUserRead['status']): number {
  return USER_STATUS_VALUES.indexOf(status)
}

/** What the «Sperre» cell shows: locked until a time, failed attempts counted, or neither. */
export function recoveryLockout(row: RecoveryUserRead): 'locked' | 'attempts' | 'none' {
  if (row.lockedUntil) return 'locked'
  if (row.failedLoginAttempts > 0) return 'attempts'
  return 'none'
}

/** KAN-1207 (UIR-04): every column of the recovery result filters (Anto, 2026-10-26), keyed by its column id, with
 * only the conditions `filterRecoveryUsers` applies — the name and the Betrieb as text; status, role, lockout,
 * password and second factor as a choice of what their cells show; the open sessions as a count. */
export function buildRecoveryFilterFields(t: Translate): FilterFieldDef[] {
  const label = (id: string) => t(`recovery.columns.${id}`)
  const text = (id: string): FilterFieldDef => ({ id, label: label(id), type: 'text', conditions: ['contains', 'equals', 'notEquals'] })
  // The name cell holds the name and the e-mail address: «enthält» finds either; «ist» would need both typed.
  const nameField: FilterFieldDef = { id: 'name', label: label('name'), type: 'text', conditions: ['contains'] }
  const choice = (id: string, options: { value: string; label: string }[]): FilterFieldDef => ({
    id, label: label(id), type: 'select', conditions: ['is', 'isNot'], options,
  })
  return [
    nameField,
    text('betrieb'),
    choice('status', USER_STATUS_VALUES.map((value) => ({ value, label: userStatusLabel(t, value) }))),
    choice('roles', [
      { value: 'manager', label: t('usersAdmin.managerBadge') },
      { value: 'staff', label: t('recovery.staffBadge') },
      { value: 'both', label: t('recovery.filters.roleBoth') },
      { value: 'none', label: t('recovery.filters.roleNone') },
    ]),
    choice('lockout', [
      { value: 'locked', label: t('recovery.filters.lockout.locked') },
      { value: 'attempts', label: t('recovery.filters.lockout.attempts') },
      { value: 'none', label: t('recovery.filters.lockout.none') },
    ]),
    choice('password', [
      { value: 'set', label: t('recovery.passwordSet') },
      { value: 'none', label: t('recovery.passwordNone') },
    ]),
    choice('mfa', [
      { value: 'enrolled', label: t('recovery.mfaEnrolled') },
      { value: 'none', label: t('recovery.mfaNone') },
    ]),
    { id: 'sessions', label: label('sessions'), type: 'number', numberFormat: 'grouped', conditions: ['equals', 'atLeast', 'atMost'] },
  ]
}

/** A search's result is one address or one Betrieb's users, read whole and sorted in the browser (ADR-158), so it
 * filters there too (ADR-338): each field reads what its cell shows. `architecture/grid-filters-are-applied.test.ts`
 * runs every offered field and condition through it. */
export function filterRecoveryUsers(
  rows: readonly RecoveryUserRead[],
  predicates: FilterPredicate[],
  fields: FilterFieldDef[],
  locale?: string,
): RecoveryUserRead[] {
  const read: Record<string, (row: RecoveryUserRead) => BrowserFilterValue> = {
    // The cell shows the name and, beside it, the e-mail address: a name filter reads both.
    name: (row) => `${userDisplayName(row)} ${row.email}`,
    betrieb: (row) => row.dealershipName || null,
    status: (row) => row.status,
    roles: (row) => recoveryRole(row),
    lockout: (row) => recoveryLockout(row),
    password: (row) => (row.hasPassword ? 'set' : 'none'),
    mfa: (row) => (row.mfaEnrolled ? 'enrolled' : 'none'),
    sessions: (row) => row.openSessions,
  }
  const offered = new Set(fields.map((field) => field.id))
  const valueOf = (row: RecoveryUserRead, fieldId: string): BrowserFilterValue => (offered.has(fieldId) && read[fieldId] ? read[fieldId](row) : undefined)
  return filterRowsInBrowser(rows, predicates, valueOf, locale)
}
