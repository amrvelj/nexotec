import type { UserRead } from '../api/types'
import { useAuth } from './AuthContext'

/** Nexotec's own staff (the `platform_admin` access role). A session that names no roles holds none: every signed-in
 * screen asks this (`shared/commissioning`), and none may fall over it. */
export function isPlatformStaff(user: UserRead | null | undefined): boolean {
  return user?.accessRoles?.includes('platform_admin') ?? false
}

/**
 * KAN-910 (D-A-45, D-A-46): who sees the «Verwaltung» group and its screens —
 * the session holding the Betriebs-Admin flag of the ACTIVE Betrieb
 * (`isActiveDealershipManager`, never `user.isDealerManager`, the home
 * Betrieb's), or platform staff. Presentation only: each endpoint stays the
 * boundary (FR-A-59, A-RULE-7) — this decides what the SPA offers, not what
 * the API allows.
 */
export function useMayAdministerBetrieb(): boolean {
  const { user, isActiveDealershipManager } = useAuth()
  return isActiveDealershipManager || isPlatformStaff(user)
}
