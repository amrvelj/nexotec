import { createContext, useCallback, useContext, useEffect, useLayoutEffect, useRef, useState, type ReactNode } from 'react'
import { notifyManager, useQueryClient } from '@tanstack/react-query'
import { api, ApiError, onUnauthorized } from '../api/client'
import type { DealershipMembershipSummary, LegalAcceptanceDue, LoginResponse, LoginStepResponse, ReadableModule, UserRead } from '../api/types'

interface AuthContextValue {
  user: UserRead | null
  activeDealership: DealershipMembershipSummary | null
  memberships: DealershipMembershipSummary[]
  /** The active dealership's licensed modules (KAN-198, D-A-04): what the
   * shell shows and `RequireEntitlement` honours. Presentation only — the
   * API answers 404 for an unlicensed module whatever the SPA renders. */
  entitlements: string[]
  /** KAN-430: the permission-matrix rows this user may write in the active
   * dealership — read through `useCanWrite`. Presentation only. */
  writableCapabilities: string[]
  /** KAN-872 (ADR-348): the modules this user reads in the active Betrieb, each with whether its
   * private figures are shown («mit Preisen») — the manager and platform staff read every module
   * with prices. Read through `useReadsWithPrices`. Presentation only: the API withholds the
   * figures itself (ADR-370). */
  readableModules: ReadableModule[]
  /** KAN-211: the manager flag of the ACTIVE Betrieb, as the session's token
   * carries it — never `user.isDealerManager`, the home Betrieb's flag. */
  isActiveDealershipManager: boolean
  /** KAN-962 PR-6: this session may deliver the pending events on demand
   * («Ereignisse zustellen», KAN-952) — a platform admin, or the manager of
   * Nexotec's own test Betrieb, never in production. The server's rule, the
   * one the route asks; presentation only. */
  mayDeliverEventsOnDemand: boolean
  /** KAN-196 (D-A-36): this session was minted without a second factor
   * while one is required — `ProtectedRoute` sends the user to enrolment. */
  mfaEnrolmentRequired: boolean
  /** KAN-214 (FR-A-39): for a manager of the active Betrieb, the ToS / DPA
   * versions it has not accepted — the prompt at login, and with `held` the
   * only screen left. Null for everyone else. Presentation only. */
  legalAcceptanceDue: LegalAcceptanceDue | null
  /** KAN-214: the manager closed this session's acceptance prompt ("Später");
   * it comes back at the next sign-in, never while `held`. */
  legalPromptDismissed: boolean
  dismissLegalPrompt: () => void
  loading: boolean
  /** KAN-196: the first step of a sign-in. Resolves with either the session
   * (already applied here) or the MFA step the caller has to complete. */
  login: (email: string, password: string) => Promise<LoginStepResponse>
  /** Applies a session another call minted (the MFA step, an accepted
   * invitation) — the same thing `login` does on its own success. */
  completeLogin: (session: LoginResponse) => void
  /** Re-reads the session from the server (after enrolling a factor, say). */
  refresh: () => Promise<void>
  logout: () => Promise<void>
  /** Re-issues the session against a different dealership from
   * `memberships` (WP-3 PR-3) — the sidebar switcher's only action.
   * Rejects when the server refuses the switch; the active dealership is
   * then unchanged, and the caller says why (KAN-237). */
  switchDealership: (dealershipId: string) => Promise<void>
}

const AuthContext = createContext<AuthContextValue | null>(null)

/**
 * KAN-1613, KAN-872: every loaded answer — rows, figures, a list's column registry — belongs to one
 * person in one Betrieb, and few query keys name either. So whoever changes the session says who
 * holds it next, before the new session is set: nothing loaded for the last holder is ever drawn
 * under the next, and an answer still in flight is cancelled. The same holder keeps everything (a
 * session read again), and a refused switch never gets here.
 *
 * On a change of Betrieb or user the screens stay mounted, and only once they have rendered without
 * the old answers do they ask again. `resetQueries` would ask at once, with what the old answers led
 * to, such as a sort by a figure the new Betrieb withholds.
 */
function useHolderOfTheCache() {
  const queryClient = useQueryClient()
  const last = useRef<string | null>(null)
  const [emptied, setEmptied] = useState(0)
  useLayoutEffect(() => {
    if (emptied === 0) return
    // Behind the observers' own notices in the same queue. A screen that asked by itself meanwhile is not asked twice.
    notifyManager.schedule(() => void queryClient.refetchQueries({ type: 'active' }, { cancelRefetch: false }))
  }, [emptied, queryClient])
  return useCallback(
    (holder: string | null) => {
      const before = last.current
      last.current = holder
      if (before === null || before === holder) return
      if (holder === null) {
        queryClient.clear()
        return
      }
      notifyManager.batch(() => queryClient.getQueryCache().getAll().forEach((query) => query.reset()))
      setEmptied((times) => times + 1)
    },
    [queryClient],
  )
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<UserRead | null>(null)
  const [activeDealership, setActiveDealership] = useState<DealershipMembershipSummary | null>(null)
  const [memberships, setMemberships] = useState<DealershipMembershipSummary[]>([])
  const [entitlements, setEntitlements] = useState<string[]>([])
  const [writableCapabilities, setWritableCapabilities] = useState<string[]>([])
  const [readableModules, setReadableModules] = useState<ReadableModule[]>([])
  const [isActiveDealershipManager, setIsActiveDealershipManager] = useState(false)
  const [mayDeliverEventsOnDemand, setMayDeliverEventsOnDemand] = useState(false)
  const [mfaEnrolmentRequired, setMfaEnrolmentRequired] = useState(false)
  const [legalAcceptanceDue, setLegalAcceptanceDue] = useState<LegalAcceptanceDue | null>(null)
  const [legalPromptDismissed, setLegalPromptDismissed] = useState(false)
  const [loading, setLoading] = useState(true)

  const holdCacheFor = useHolderOfTheCache()

  const applySession = useCallback((res: LoginResponse) => {
    holdCacheFor(`${res.user.id}/${res.activeDealership.id}`)
    setUser(res.user)
    setActiveDealership(res.activeDealership)
    setMemberships(res.memberships)
    setEntitlements(res.entitlements ?? [])
    setWritableCapabilities(res.writableCapabilities ?? [])
    setReadableModules(res.readableModules ?? [])
    setIsActiveDealershipManager(res.isActiveDealershipManager ?? false)
    setMayDeliverEventsOnDemand(res.mayDeliverEventsOnDemand ?? false)
    setMfaEnrolmentRequired(res.mfaEnrolmentRequired ?? false)
    setLegalAcceptanceDue(res.legalAcceptanceDue ?? null)
  }, [holdCacheFor])

  const clearSession = useCallback(() => {
    holdCacheFor(null)
    setUser(null)
    setActiveDealership(null)
    setMemberships([])
    setEntitlements([])
    setIsActiveDealershipManager(false)
    setMayDeliverEventsOnDemand(false)
    setWritableCapabilities([])
    setReadableModules([])
    setMfaEnrolmentRequired(false)
    setLegalAcceptanceDue(null)
    setLegalPromptDismissed(false)
  }, [holdCacheFor])

  // KAN-237 — a 401 from any API call ends the client session; with no
  // user, ProtectedRoute routes to the login screen. See api/client.ts for
  // why this cannot loop on /login or the reset/invitation screens.
  useEffect(() => onUnauthorized(clearSession), [clearSession])

  useEffect(() => {
    // Restores "logged in as X" from the still-valid httpOnly cookie after
    // a page reload — see GET /v1/auth/me's docstring for why this exists.
    api
      .get<LoginResponse>('/auth/me')
      .then(applySession)
      .catch(clearSession)
      .finally(() => setLoading(false))
  }, [applySession, clearSession])

  const login = useCallback(
    async (email: string, password: string) => {
      const step = await api.post<LoginStepResponse>('/auth/login', { email, password })
      // A new sign-in prompts again (FR-A-39: «at every login»).
      setLegalPromptDismissed(false)
      if (step.session) applySession(step.session)
      return step
    },
    [applySession]
  )

  const refresh = useCallback(async () => {
    applySession(await api.get<LoginResponse>('/auth/me'))
  }, [applySession])

  const logout = useCallback(async () => {
    try {
      await api.post('/auth/logout')
    } finally {
      clearSession()
    }
  }, [clearSession])

  const switchDealership = useCallback(
    async (dealershipId: string) => {
      try {
        const res = await api.post<LoginResponse>('/auth/switch-dealership', { dealershipId })
        applySession(res)
      } catch (err) {
        // A 403 is a membership revoked since the switcher was filled:
        // re-read the list (GET /auth/me reads it from the database since
        // KAN-237) so the refused dealership is no longer offered. The
        // session itself — and with it the active dealership — is
        // unchanged.
        if (err instanceof ApiError && err.status === 403) {
          void api.get<LoginResponse>('/auth/me').then(applySession, () => undefined)
        }
        throw err
      }
    },
    [applySession]
  )

  return (
    <AuthContext.Provider
      value={{
        user,
        activeDealership,
        memberships,
        entitlements,
        writableCapabilities,
        readableModules,
        isActiveDealershipManager,
        mayDeliverEventsOnDemand,
        mfaEnrolmentRequired,
        legalAcceptanceDue,
        legalPromptDismissed,
        dismissLegalPrompt: () => setLegalPromptDismissed(true),
        loading,
        login,
        completeLogin: applySession,
        refresh,
        logout,
        switchDealership,
      }}
    >
      {children}
    </AuthContext.Provider>
  )
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext)
  if (!ctx) throw new Error('useAuth must be used within an AuthProvider')
  return ctx
}
