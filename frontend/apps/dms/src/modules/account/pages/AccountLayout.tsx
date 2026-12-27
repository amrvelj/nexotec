import { Stack } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { Outlet, useLocation, useNavigate } from 'react-router-dom'
import { DetailTabs, PageTitle } from '@nexotec/ui-kit'
import { useAuth } from '../../../auth/AuthContext'
import { ACCOUNT_TABS, type AccountTab } from '../accountKeys'

const TAB_LABEL_KEY: Record<AccountTab, string> = {
  profile: 'account.tabs.profile',
  security: 'account.tabs.security',
  mailbox: 'account.tabs.mailbox',
  'connected-accounts': 'account.tabs.connectedAccounts',
  signature: 'account.tabs.signature',
  notifications: 'account.tabs.notifications',
}

/**
 * My account (KAN-201; Dealer Administration "My account" — every user, not
 * only the manager): Profile · Security · My mailbox (KAN-215) · Connected accounts · Signature ·
 * Notifications (KAN-216),
 * one route per tab so a link names the tab. A session that still owes a
 * second factor sees the Security tab alone — the API refuses the others
 * until a factor is enrolled (KAN-196).
 */
export function AccountLayout() {
  const { t } = useTranslation()
  const { mfaEnrolmentRequired } = useAuth()
  const location = useLocation()
  const navigate = useNavigate()
  const tabs = mfaEnrolmentRequired ? (['security'] as const) : ACCOUNT_TABS
  const active = ACCOUNT_TABS.find((tab) => location.pathname === `/account/${tab}`) ?? 'profile'

  return (
    <Stack gap="lg" p="md" maw={880}>
      <PageTitle>{t('account.title')}</PageTitle>
      <DetailTabs
        tabs={tabs.map((id) => ({ id, label: t(TAB_LABEL_KEY[id]) }))}
        activeTab={active}
        onTabChange={(id) => navigate(`/account/${id}`)}
      />
      <Outlet />
    </Stack>
  )
}
