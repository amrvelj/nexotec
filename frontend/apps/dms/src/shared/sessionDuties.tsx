import { useEffect, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { EnvironmentNotice } from '@nexotec/ui-kit'
import { useAuth } from '../auth/AuthContext'
import { outboxWorkerAbsent } from '../config/deployment'
import { SupportSessionBanner } from '../shared/supportSession/SupportSessionBanner'
import { useSupportSession } from '../shared/supportSession/useSupportSession'
import { rebindPushToThisSession } from '../utils/webPush'
import { OutboxDrainAction } from './OutboxDrainAction'

/**
 * What every signed-in shell does for its session, whichever shell it is (KAN-814 part 4b): the
 * desktop's `DmsShell` and the technician's phone layout (`PhoneLayout`) both call these, so a
 * screen outside the sidebar still speaks the user's language, says a running support session
 * and the deployment notice in the one notice slot (ADR-084, D-A-05), and binds push to this
 * session (FR-A-49).
 */

/** FR-13: the stored UI language retranslates the app, whatever screen the session opens on. */
export function useApplyUiLanguage(uiLanguage: string) {
  const { i18n } = useTranslation()
  useEffect(() => {
    void i18n.changeLanguage(uiLanguage)
  }, [uiLanguage, i18n])
}

/** A browser that already pushes binds its subscription to this new session. */
export function useRebindPush(inboxReachable: boolean) {
  const { user } = useAuth()
  useEffect(() => {
    if (inboxReachable) void rebindPushToThisSession()
  }, [inboxReachable, user?.id])
}

/** The notice slot's content (ADR-084): KAN-221's support-access banner stacked above KAN-275's
 * deployment notice when both apply — never a second banner; undefined when there is none. */
export function useSessionNotice(): ReactNode | undefined {
  const { t } = useTranslation()
  const { user } = useAuth()
  const supportSession = useSupportSession(Boolean(user)).data?.session ?? null
  const isPlatformAdmin = user?.accessRoles.includes('platform_admin') ?? false
  if (!supportSession && !outboxWorkerAbsent()) return undefined
  return (
    <>
      {supportSession && <SupportSessionBanner session={supportSession} />}
      {outboxWorkerAbsent() && (
        // KAN-952: a platform admin delivers the pending events from here, once (drain on demand).
        <EnvironmentNotice action={isPlatformAdmin ? <OutboxDrainAction /> : undefined}>
          {t('shell.environmentNotice.outboxWorkerAbsent')}
        </EnvironmentNotice>
      )}
    </>
  )
}
