import { ActionIcon, Menu } from '@mantine/core'
import { Bell, LogOut, Menu as MenuIcon } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router-dom'
import { useAuth } from '../../../auth/AuthContext'

/**
 * The phone shell's one menu (KAN-814 part 4b): what the desktop keeps in the sidebar's
 * footer that a technician needs on his phone — his notifications and signing out.
 */
export function PhoneMenu() {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const { logout } = useAuth()
  return (
    <Menu position="bottom-end" withinPortal>
      <Menu.Target>
        <ActionIcon variant="subtle" color="gray" size={44} aria-label={t('workshop.menu.open')}>
          <MenuIcon size={20} aria-hidden />
        </ActionIcon>
      </Menu.Target>
      <Menu.Dropdown>
        <Menu.Item leftSection={<Bell size={16} aria-hidden />} onClick={() => navigate('/notifications')}>
          {t('workshop.menu.notifications')}
        </Menu.Item>
        <Menu.Item
          leftSection={<LogOut size={16} aria-hidden />}
          onClick={async () => {
            await logout()
            navigate('/login', { replace: true })
          }}
        >
          {t('workshop.menu.signOut')}
        </Menu.Item>
      </Menu.Dropdown>
    </Menu>
  )
}
