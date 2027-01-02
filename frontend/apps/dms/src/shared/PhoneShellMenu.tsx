import { forwardRef, type ComponentPropsWithoutRef } from 'react'
import { ActionIcon, Menu, Text } from '@mantine/core'
import { Check, LogOut, Menu as MenuIcon, type LucideIcon } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router-dom'
import { useAuth } from '../auth/AuthContext'
import { LANGUAGE_ORDER } from '../i18n/languageEndonyms'
import { useUiPreferencesContext } from './UiPreferencesContext'

/** One of a set of choices in a menu. Mantine's `Menu.Item` names every entry a plain `menuitem`
 * and has no radio entry, so the role a screen reader needs for «chosen» is set here. */
const RadioEntry = forwardRef<HTMLButtonElement, ComponentPropsWithoutRef<'button'>>(function RadioEntry(props, ref) {
  return <button type="button" {...props} ref={ref} role="menuitemradio" />
})

export interface PhoneMenuEntry {
  label: string
  icon: LucideIcon
  /** Where it leads, or what it does. */
  to?: string
  onSelect?: () => void
}

/**
 * The phone shell's one menu (KAN-814 part 4b): the area's own entries (`entries`), then what the
 * desktop keeps in the sidebar's footer that a person needs on the phone: the UI language and
 * signing out. The language is the user's own setting, the desk's (FR-13; Anto, 2026-12-24,
 * KAN-1182), its entries a thumb's size like the shell's other controls.
 */
export function PhoneShellMenu({ entries = [] }: { entries?: PhoneMenuEntry[] }) {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const { logout } = useAuth()
  const { uiLanguage, setUiLanguage } = useUiPreferencesContext()
  return (
    <Menu position="bottom-end" withinPortal styles={{ item: { minHeight: 44 } }}>
      <Menu.Target>
        <ActionIcon variant="subtle" color="gray" size={44} aria-label={t('shell.phoneMenu.open')}>
          <MenuIcon size={20} aria-hidden />
        </ActionIcon>
      </Menu.Target>
      <Menu.Dropdown>
        {entries.map(({ label, icon: Icon, to, onSelect }) => (
          <Menu.Item key={label} leftSection={<Icon size={16} aria-hidden />} onClick={onSelect ?? (() => to && navigate(to))}>
            {label}
          </Menu.Item>
        ))}
        {entries.length > 0 && <Menu.Divider />}
        <div role="group" aria-label={t('shell.phoneMenu.language')}>
          <Menu.Label>{t('shell.phoneMenu.language')}</Menu.Label>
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
              {t(`shell.phoneMenu.languages.${code}`)}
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
          {t('shell.signOut')}
        </Menu.Item>
      </Menu.Dropdown>
    </Menu>
  )
}
