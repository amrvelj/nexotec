import type { TFunction } from 'i18next'
import type { FilterFieldDef, FilterPredicate } from '@nexotec/ui-kit'
import type { AccessRole, EmploymentStatus, GridSchemaRead, StandardTextCategory, UserRole, UserStatus } from '../../api/types'
import { filterFieldsFromGridSchema, listQueryFilter } from '../../shared/grid/gridSchema'
import { apiRefusalText } from '../../shared/apiRefusal'

type T = (key: string, options?: Record<string, unknown>) => string

/**
 * KAN-200 — the Users screen's vocabularies, translated at render time
 * (never a module-level constant: the labels follow the UI language).
 */

export const USER_ROLE_VALUES: UserRole[] = ['sales', 'service_advisor', 'finance_manager', 'gm', 'admin', 'technician', 'parts', 'other']

/** The functional roles a manager can grant (RP-3). `platform_admin` is
 * Nexotec staff only (KAN-97) and never offered here. */
export const GRANTABLE_ACCESS_ROLES: AccessRole[] = ['sales', 'aftersales', 'parts', 'inventory', 'finance', 'technician', 'auditor']

export const USER_STATUS_VALUES: UserStatus[] = ['invited', 'active', 'suspended', 'deactivated']

export const TEXT_CATEGORY_VALUES: StandardTextCategory[] = ['document', 'email', 'sms', 'whatsapp', 'internal_note', 'workshop']

export function userRoleLabel(t: T, role: UserRole): string {
  return t(`userRole.${role}`)
}

export function accessRoleLabel(t: T, role: AccessRole): string {
  return t(`usersAdmin.accessRole.${role}`)
}

/** KAN-1640 — what a role may change, in one sentence, held to the permission matrix
 * (`accessRoleWrites.json`, `tests/test_kan1640_role_texts_follow_the_matrix.py`). What it may
 * read is the Betrieb's setting (`usersAdmin.accessRoleReadNote`). Staff's role has none. */
export function accessRoleSummary(t: T, role: AccessRole): string | null {
  return role === 'platform_admin' ? null : t(`usersAdmin.accessRoleSummary.${role}`)
}

export function employmentStatusLabel(t: T, status: EmploymentStatus): string {
  return t(`usersAdmin.employmentStatus.${status}`)
}

/** The list's status cell: an invited user whose invitation ran out reads
 * "invitation expired", never "active" nor a bare "invited" (FR-A-11). */
export type DisplayUserStatus = UserStatus | 'invitation_expired'

export function displayUserStatus(status: UserStatus, invitationExpiresAt: string | null | undefined, now: Date = new Date()): DisplayUserStatus {
  if (status === 'invited' && invitationExpiresAt && new Date(invitationExpiresAt).getTime() < now.getTime()) return 'invitation_expired'
  return status
}

export function userStatusLabel(t: T, status: DisplayUserStatus): string {
  return t(`usersAdmin.status.${status}`)
}

export function userStatusTone(status: DisplayUserStatus): 'success' | 'warning' | 'slate' | 'destructive' | 'informational' {
  switch (status) {
    case 'active':
      return 'success'
    case 'invited':
      return 'informational'
    case 'invitation_expired':
      return 'warning'
    case 'suspended':
      return 'warning'
    case 'deactivated':
      return 'slate'
  }
}

/** The deactivation dialog's group labels (module + group, from the registry). */
// A group a module reports that has no label in the bundles renders the loud
// missing-key marker (ui-i18n.md): a new provider group ships with its four labels.
export function ownedGroupLabel(t: T, module: string, group: string): string {
  return t(`usersAdmin.ownedGroup.${module}.${group}`)
}

export function userDisplayName(user: { firstName: string; lastName: string }): string {
  return `${user.firstName} ${user.lastName}`.trim()
}

/**
 * KAN-200, KAN-437 — a user-administration refusal in the UI language: the
 * shared reasons (`last_manager`, FR-A-13's refusal, among them), else the
 * action's own wording (`fallbackKey`); never the API's English text.
 */
export function refusalText(t: TFunction, err: unknown, fallbackKey = 'common.requestFailed'): string {
  return apiRefusalText(t, err, fallbackKey)
}

const PROBLEM_REASONS = new Set(['undecided', 'decided_twice', 'not_owned', 'self', 'colleague_not_active', 'colleague_cannot_act_there'])

/** One entry of a reassignment 422's `details.problems[]`, in the UI language;
 * one whose reason the bundles do not know says so generically, never in the
 * API's words (KAN-437). */
export function reassignmentProblemText(t: T, entry: unknown): string {
  const problem = (typeof entry === 'object' && entry !== null ? entry : {}) as { module?: string; group?: string; reason?: string; count?: number }
  const what = problem.module && problem.group ? ownedGroupLabel(t, problem.module, problem.group) : ''
  if (problem.reason && PROBLEM_REASONS.has(problem.reason)) {
    return t(`usersAdmin.deactivate.problems.${problem.reason}`, { what, count: problem.count ?? 0 })
  }
  return what ? t('usersAdmin.deactivate.problems.other', { what }) : t('common.requestFailed')
}

/** The Users list's filter fields (KAN-461 PR-4b): every field of the served grid
 * schema (`GET /v1/dealerships/{id}/users/grid-schema`), with the conditions the
 * endpoint applies. Empty until the schema has arrived: a predicate from a link then
 * waits, it is not dropped (the page sends nothing before the schema). */
export function buildUserFilterFields(t: T, schema: GridSchemaRead | undefined): FilterFieldDef[] {
  return schema ? filterFieldsFromGridSchema(schema, t) : []
}

/**
 * The Users list's filters as `GET /v1/dealerships/{id}/users` takes them: one `filter`
 * parameter per predicate, `field:condition[:value]` (the list-query layer, ADR-179),
 * beside the status chip and the search box. Every offered field and condition is
 * sent; `architecture/grid-filters-are-applied.test.ts` fails if one is not.
 */
export function applyUserFilters(params: URLSearchParams, predicates: FilterPredicate[], fields: FilterFieldDef[]): void {
  for (const predicate of predicates) {
    const filter = listQueryFilter(predicate, fields)
    if (filter !== null) params.append('filter', filter)
  }
}
