import { useEffect, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { EnvironmentNotice } from '@nexotec/ui-kit'
import { useAuth } from '../auth/AuthContext'
import { outboxWorkerAbsent } from '../config/deployment'
import { CommissioningBanner } from '../shared/commissioning/CommissioningBanner'
import { useCommissioning } from '../shared/commissioning/useCommissioning'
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

/** The notice slot's content (ADR-084), what applies stacked in one slot — never a second banner:
 * KAN-221's support-access banner first (someone acts in a person's account), then the Betrieb a
 * Nexotec employee has open (KAN-914), then KAN-275's deployment notice; undefined when there is none. */
export function useSessionNotice(): ReactNode | undefined {
  const { t } = useTranslation()
  const { user, mayDeliverEventsOnDemand } = useAuth()
  const supportSession = useSupportSession(Boolean(user)).data?.session ?? null
  const { chosen } = useCommissioning()
  if (!supportSession && !chosen && !outboxWorkerAbsent()) return undefined
  return (
    <>
      {supportSession && <SupportSessionBanner session={supportSession} />}
      {chosen && <CommissioningBanner betrieb={chosen} />}
      {outboxWorkerAbsent() && (
        // KAN-952: the pending events are delivered from here, once (drain on demand), by whom the
        // session says may: a platform admin, or the test Betrieb's manager (KAN-962 PR-6).
        <EnvironmentNotice action={mayDeliverEventsOnDemand ? <OutboxDrainAction /> : undefined}>
          {t('shell.environmentNotice.outboxWorkerAbsent')}
        </EnvironmentNotice>
      )}
    </>
  )
}
