import { Outlet } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { PhoneShell } from '@nexotec/ui-kit'
import { ProtectedRoute } from '../shared/routes/ProtectedRoute'
import { UiPreferencesProvider, useUiPreferencesContext } from '../shared/UiPreferencesContext'
import { useAuth } from '../auth/AuthContext'
import { RouteSuspense } from './RouteSuspense'
import { useReturnToDesktopStart } from '../shared/PhoneStart'
import { CommissioningBounds } from '../shared/commissioning/CommissioningBounds'
import { formatDocumentTitle } from '../shared/documentTitle'
import { PerSession, useApplyUiLanguage, useRebindPush, useSessionNotice } from '../shared/sessionDuties'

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
  const { t } = useTranslation()
  const { mfaEnrolmentRequired } = useAuth()
  const { uiLanguage } = useUiPreferencesContext()
  useApplyUiLanguage(uiLanguage)
  useRebindPush(!mfaEnrolmentRequired)
  useReturnToDesktopStart()
  // KAN-1706: the pages bring their own phone shell; what stands in for one of them needs it from here.
  const notice = useSessionNotice()
  const title = t('shell.commissioning.notHere.title')
  return (
    <PerSession>
      <CommissioningBounds
        frame={(page) => (
          <PhoneShell title={title} documentTitle={formatDocumentTitle(t, title)} notice={notice}>
            {page}
          </PhoneShell>
        )}
      >
        <RouteSuspense fill>
          <Outlet />
        </RouteSuspense>
      </CommissioningBounds>
    </PerSession>
  )
}
