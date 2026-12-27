import { forwardRef, type ComponentPropsWithoutRef } from 'react'
import { ActionIcon, Menu, Text } from '@mantine/core'
import { Bell, Check, LogOut, Menu as MenuIcon } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router-dom'
import { useAuth } from '../../../auth/AuthContext'
import { useUiPreferencesContext } from '../../../shared/UiPreferencesContext'
import { LANGUAGE_ORDER } from '../../../i18n/languageEndonyms'

/** The phone's own address for the inbox (KAN-1179): the menu's «Benachrichtigungen» opens it. */
export const WORKSHOP_NOTIFICATIONS_PATH = '/workshop/notifications'

/** One of a set of choices in a menu. Mantine's `Menu.Item` names every entry a plain `menuitem`
 * and has no radio entry, so the role a screen reader needs for «chosen» is set here. */
const RadioEntry = forwardRef<HTMLButtonElement, ComponentPropsWithoutRef<'button'>>(function RadioEntry(props, ref) {
  return <button type="button" {...props} ref={ref} role="menuitemradio" />
})

/**
 * The phone shell's one menu (KAN-814 part 4b): what the desktop keeps in the sidebar's
 * footer that a technician needs on his phone — his notifications, the UI language and signing
 * out. The notifications open in the phone shell, never the desk inbox (KAN-1179). The language
 * is the user's own setting, the desk's (FR-13; Anto, 2026-12-24, KAN-1182), its entries a
 * thumb's size like the shell's other controls.
 */
export function PhoneMenu() {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const { logout } = useAuth()
  const { uiLanguage, setUiLanguage } = useUiPreferencesContext()
  return (
    <Menu position="bottom-end" withinPortal styles={{ item: { minHeight: 44 } }}>
      <Menu.Target>
        <ActionIcon variant="subtle" color="gray" size={44} aria-label={t('workshop.menu.open')}>
          <MenuIcon size={20} aria-hidden />
        </ActionIcon>
      </Menu.Target>
      <Menu.Dropdown>
        <Menu.Item leftSection={<Bell size={16} aria-hidden />} onClick={() => navigate(WORKSHOP_NOTIFICATIONS_PATH)}>
          {t('workshop.menu.notifications')}
        </Menu.Item>
        <Menu.Divider />
        <div role="group" aria-label={t('workshop.menu.language')}>
          <Menu.Label>{t('workshop.menu.language')}</Menu.Label>
          {LANGUAGE_ORDER.map((code) => (
            <Menu.Item
              key={code}
              component={RadioEntry}
              aria-checked={code === uiLanguage}
              leftSection={
                <Text span size="xs" fw={600} c="dimmed" w={16}>
                  {code.toUpperCase()}
                </Text>
              }
              rightSection={code === uiLanguage ? <Check size={16} aria-hidden /> : null}
              onClick={() => setUiLanguage(code)}
            >
              {t(`workshop.menu.languages.${code}`)}
            </Menu.Item>
          ))}
        </div>
        <Menu.Divider />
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
