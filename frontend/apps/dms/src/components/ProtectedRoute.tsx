import type { ReactNode } from 'react'
import { Navigate, useLocation } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { PhoneSkeleton, ShellSkeleton } from '@nexotec/ui-kit'
import { useAuth } from '../auth/AuthContext'
import { advancedSectionPath } from '../shared/administrationMenus'
import { LEGAL_ACCEPTANCE_ROUTE, LegalAcceptancePrompt } from './setup/LegalAcceptancePrompt'

export const ACCOUNT_SECURITY_PATH = '/account/security'
// KAN-214 — the manager's first screen while the Betrieb is being set up,
// and what everyone else sees then. Routes of lazy pages (App.tsx). Since KAN-910 the checklist is
// a section of «Erweitert» (criterion 23).
export const SETUP_CHECKLIST_PATH = advancedSectionPath({ id: 'setup' })
export const SETUP_IN_PROGRESS_ROUTE = '/setup-in-progress'
// KAN-910 (D-A-46): the status page, in the account menu for every user.
export const STATUS_PATH = '/status'

const underPath = (pathname: string, prefix: string) => pathname === prefix || pathname.startsWith(prefix + '/')

/** `shell`: which shell the screens stand in, so what stands in for it while the session is read has its shape. */
export function ProtectedRoute({ children, shell = 'desktop' }: { children: ReactNode; shell?: 'desktop' | 'phone' }) {
  const { t } = useTranslation()
  const { user, loading, mfaEnrolmentRequired, activeDealership, isActiveDealershipManager, legalAcceptanceDue } = useAuth()
  const location = useLocation()

  if (loading) {
    // KAN-946: the shell's own shape, never a spinner on an empty window (§ Feedback: Skeleton).
    return shell === 'phone' ? <PhoneSkeleton label={t('common.loading')} /> : <ShellSkeleton label={t('common.loading')} />
  }

  if (!user) {
    return <Navigate to="/login" replace />
  }

  // KAN-196 (D-A-36, FR-AU-11): a session minted without a second factor
  // while the Betrieb — or the platform, for staff — requires one goes to
  // enrolment before any other screen.
  if (mfaEnrolmentRequired && location.pathname !== ACCOUNT_SECURITY_PATH) {
    return <Navigate to={ACCOUNT_SECURITY_PATH} replace />
  }

  const path = location.pathname
  const isStaff = user.accessRoles.includes('platform_admin')

  // KAN-214 (D-A-21): until «Betrieb aktivieren» the manager reaches Dealer
  // Administration and My account, landing on the checklist; everyone else
  // sees «Betrieb wird eingerichtet». Presentation only — the server answers
  // 404 to every module route meanwhile. Staff set the Betrieb up and are
  // never held here.
  if (activeDealership?.status === 'pending_onboarding' && !isStaff) {
    const accountOrInbox = underPath(path, '/account') || underPath(path, '/notifications')
    if (isActiveDealershipManager) {
      // KAN-910: /status moved out of /administration and is still the manager's while the
      // Betrieb is being set up, as /administration/status was.
      const administration = underPath(path, '/administration') || underPath(path, STATUS_PATH)
      if (!administration && !accountOrInbox) return <Navigate to={SETUP_CHECKLIST_PATH} replace />
    } else if (path !== SETUP_IN_PROGRESS_ROUTE && !accountOrInbox) {
      return <Navigate to={SETUP_IN_PROGRESS_ROUTE} replace />
    }
  }

  // KAN-214 (FR-A-39, Q1 A): past the grace for a new ToS / DPA version a
  // manager reaches only the acceptance (the server holds the rest with 403).
  if (legalAcceptanceDue?.held && path !== LEGAL_ACCEPTANCE_ROUTE && !underPath(path, '/account')) {
    return <Navigate to={LEGAL_ACCEPTANCE_ROUTE} replace />
  }

  return (
    <>
      {children}
      <LegalAcceptancePrompt />
    </>
  )
}
