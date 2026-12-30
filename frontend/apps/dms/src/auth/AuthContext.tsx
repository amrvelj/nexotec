import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from 'react'
import { api, ApiError, onUnauthorized } from '../api/client'
import type { DealershipMembershipSummary, LegalAcceptanceDue, LoginResponse, LoginStepResponse, ReadableModule, UserRead } from '../api/types'
import { useHolderOfTheCache } from './holderOfTheCache'
import { openSessionTab, type SessionTab } from './sessionAcrossTabs'
import { setSignedInUser } from './signedInUser'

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
   * invitation) — the same thing `login` does on its own success. What was
   * asked before it has nothing to say about it (KAN-1844). */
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
  const signIns = useRef(0)
  // KAN-1811: who this tab shows (`<userId>/<dealershipId>`, null while nobody), and its line to the browser's other tabs.
  const holder = useRef<string | null>(null)
  // The session the cookie carries as far as this tab knows: its own last change, or the last one another tab announced
  // (ahead of `holder` while the session is read again).
  const heard = useRef<string | null>(null)
  const tab = useRef<SessionTab | null>(null)
  const rereads = useRef(0)

  const applySession = useCallback((res: LoginResponse, signedIn = false) => {
    holder.current = `${res.user.id}/${res.activeDealership.id}`
    heard.current = holder.current
    holdCacheFor(holder.current, signedIn)
    setSignedInUser(res.user.id)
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
    // Whoever is signed in is known now. After a sign-in the opening «who am I» below may never be heard.
    setLoading(false)
  }, [holdCacheFor])

  const completeLogin = useCallback((session: LoginResponse) => {
    signIns.current += 1
    rereads.current += 1 // a session read for another tab's change is no longer the one on
    applySession(session, true)
    tab.current?.announce(holder.current)
  }, [applySession])

  const clearSession = useCallback(() => {
    holder.current = null
    heard.current = null
    holdCacheFor(null)
    setSignedInUser(null)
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

  // KAN-1811: another tab of this browser changed the session the cookie carries. This tab shows nothing more of the
  // one before — its cache and its requests end, its screen gives way to the skeleton — and reads the session that
  // is on, which mounts the page afresh (`PerSession`). Signed out elsewhere, it is signed out here.
  useEffect(() => {
    const opened = openSessionTab()
    tab.current = opened
    const stop = opened.listen((next) => {
      // Compared with the last session heard of, not the one shown: a second change while the first is read again
      // (A, then B, then A again) is a change too.
      if (next === heard.current) return
      heard.current = next
      rereads.current += 1
      const reread = rereads.current
      if (next === null) {
        clearSession()
        return
      }
      // Nobody is signed in here until the session is read: what the page writes as it unmounts (a layout still on its
      // debounce, a record opened) asks who is, and must not go out in the next person's name (KAN-1655).
      setSignedInUser(null)
      holdCacheFor(next)
      setLoading(true)
      api
        .get<LoginResponse>('/auth/me')
        .then((res) => {
          if (reread === rereads.current) applySession(res)
        })
        .catch(() => {
          if (reread === rereads.current) clearSession()
        })
        .finally(() => {
          if (reread === rereads.current) setLoading(false)
        })
    })
    return () => {
      stop()
      opened.close()
      tab.current = null
    }
  }, [applySession, clearSession, holdCacheFor])

  useEffect(() => {
    // Restores "logged in as X" from the still-valid httpOnly cookie after
    // a page reload — see GET /v1/auth/me's docstring for why this exists.
    api
      .get<LoginResponse>('/auth/me')
      .then((res) => applySession(res))
      .catch(clearSession)
      .finally(() => setLoading(false))
  }, [applySession, clearSession])

  const login = useCallback(
    async (email: string, password: string) => {
      const step = await api.post<LoginStepResponse>('/auth/login', { email, password }, undefined, { mayRepeat: true, outlivesSession: true })
      // A new sign-in prompts again (FR-A-39: «at every login»).
      setLegalPromptDismissed(false)
      if (step.session) completeLogin(step.session)
      return step
    },
    [completeLogin]
  )

  const refresh = useCallback(async () => {
    applySession(await api.get<LoginResponse>('/auth/me'))
  }, [applySession])

  const logout = useCallback(async () => {
    const before = signIns.current
    try {
      await api.post('/auth/logout', undefined, undefined, { outlivesSession: true })
    } catch (err) {
      // Somebody signed in meanwhile: the sign-out that failed was not theirs. One that succeeded took their cookie too.
      if (signIns.current === before) clearSession()
      throw err
    }
    rereads.current += 1
    clearSession()
    tab.current?.announce(null)
  }, [clearSession])

  const switchDealership = useCallback(
    async (dealershipId: string) => {
      try {
        const res = await api.post<LoginResponse>('/auth/switch-dealership', { dealershipId }, undefined, { outlivesSession: true })
        rereads.current += 1
        applySession(res)
        tab.current?.announce(holder.current)
      } catch (err) {
        // A 403 is a membership revoked since the switcher was filled:
        // re-read the list (GET /auth/me reads it from the database since
        // KAN-237) so the refused dealership is no longer offered. The
        // session itself — and with it the active dealership — is
        // unchanged.
        if (err instanceof ApiError && err.status === 403) {
          void api.get<LoginResponse>('/auth/me').then((read) => applySession(read), () => undefined)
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
        completeLogin,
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
