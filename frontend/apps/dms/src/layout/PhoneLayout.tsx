import { Outlet } from 'react-router-dom'
import { ProtectedRoute } from '../shared/routes/ProtectedRoute'
import { UiPreferencesProvider, useUiPreferencesContext } from '../shared/UiPreferencesContext'
import { useAuth } from '../auth/AuthContext'
import { RouteSuspense } from './RouteSuspense'
import { useReturnToDesktopStart } from '../shared/PhoneStart'
import { PerSession, useApplyUiLanguage, useRebindPush } from '../shared/sessionDuties'

/**
 * KAN-814 part 4b (Anto, 2026-11-30; ADR-245): the technician's phone screens — signed in like
 * every screen (`ProtectedRoute`), without the desktop shell. Each page draws the kit's
 * `PhoneShell`; this layout does the session's duties the desktop shell does (`sessionDuties`):
 * the stored UI language and push bound to this session. The pages put the notice slot
 * (`useSessionNotice`) into their shell.
 */
export function PhoneLayout() {
  return (
    <ProtectedRoute shell="phone">
      <UiPreferencesProvider>
        <PhoneSession />
      </UiPreferencesProvider>
    </ProtectedRoute>
  )
}

function PhoneSession() {
  const { mfaEnrolmentRequired } = useAuth()
  const { uiLanguage } = useUiPreferencesContext()
  useApplyUiLanguage(uiLanguage)
  useRebindPush(!mfaEnrolmentRequired)
  useReturnToDesktopStart()
  return (
    <PerSession>
      <RouteSuspense fill>
        <Outlet />
      </RouteSuspense>
    </PerSession>
  )
}
