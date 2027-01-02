import { Bell, CalendarDays } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { PhoneShellMenu } from '../../../shared/PhoneShellMenu'
import { MY_TIME_PATH } from '../../../shared/PhoneStart'

/** The phone's own address for the inbox (KAN-1179): the menu's «Benachrichtigungen» opens it. */
export const WORKSHOP_NOTIFICATIONS_PATH = '/workshop/notifications'

/** The workshop's phone menu: the technician's notifications, in the phone shell and never the desk inbox
 * (KAN-1179), and his own time with his absences (KAN-1873). */
export function PhoneMenu() {
  const { t } = useTranslation()
  return (
    <PhoneShellMenu
      entries={[
        { label: t('workshop.menu.notifications'), icon: Bell, to: WORKSHOP_NOTIFICATIONS_PATH },
        { label: t('workshop.menu.myTime'), icon: CalendarDays, to: MY_TIME_PATH },
      ]}
    />
  )
}
