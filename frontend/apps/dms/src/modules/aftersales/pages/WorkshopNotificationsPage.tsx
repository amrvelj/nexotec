import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router-dom'
import { PhoneShell } from '@nexotec/ui-kit'
import { formatDocumentTitle } from '../../../shared/documentTitle'
import { useSessionNotice } from '../../../shared/sessionDuties'
import { NotificationInbox } from '../../../pages/NotificationsPage'
import { PhoneMenu } from '../phone/PhoneMenu'

/**
 * KAN-1179: the technician's notifications on his phone. The phone menu used to open the desk
 * inbox (`/notifications`), which drew the desk shell squeezed to 390 px with no way back.
 * The same inbox (`NotificationInbox`) now stands in the phone shell, with the back control
 * to «Meine Arbeiten» that P2 has. The desk inbox at desk widths is unchanged.
 */
export function WorkshopNotificationsPage() {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const notice = useSessionNotice()
  const title = t('notifications.title')
  return (
    <PhoneShell
      title={title}
      documentTitle={formatDocumentTitle(t, title)}
      back={{ label: t('workshop.back'), onClick: () => navigate('/workshop') }}
      actions={<PhoneMenu />}
      notice={notice}
    >
      <NotificationInbox layout="phone" />
    </PhoneShell>
  )
}
