import { useTranslation } from 'react-i18next'
import { useSetBreadcrumb } from '@nexotec/ui-kit'
import { NotificationInbox } from '../components/NotificationInbox'

/**
 * The inbox (KAN-216; Dealer Administration FR-A-50): every notification,
 * newest first, read or unread, each with a link to its subject; kept 90
 * days. It is the record — a push only points here. The «unread» filter
 * lives in the URL (ADR-056). Opening an entry marks it read and goes to
 * its subject.
 */
export function NotificationsPage() {
  const { t } = useTranslation()
  useSetBreadcrumb([t('notifications.title')])
  return <NotificationInbox layout="desk" />
}
