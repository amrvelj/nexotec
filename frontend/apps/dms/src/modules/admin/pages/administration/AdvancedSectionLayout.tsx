import { Stack, Text } from '@mantine/core'
import { ArrowLeft } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Link, Outlet, useLocation } from 'react-router-dom'
import { PageTitle, slate, useSetBreadcrumb } from '@nexotec/ui-kit'
import { ADVANCED_MENU, advancedSectionAt, type AdvancedSectionId } from '../../../../shared/administrationMenus'

/** What each section says of itself under its title. */
const SUBTITLE_KEYS: Record<AdvancedSectionId, string> = {
  setup: 'setup.subtitle',
  'company-data': 'advanced.subtitles.company-data',
  security: 'advanced.lines.security',
  'number-ranges': 'numberRanges.subtitle',
  export: 'dataExport.subtitle',
  'support-sessions': 'supportSessions.log.intro',
  branding: 'branding.subtitle',
  letterhead: 'letterhead.subtitle',
  integrations: 'advanced.lines.integrations',
  mail: 'mail.subtitle',
  ai: 'aiPrompts.subtitle',
  'base-values': 'advanced.subtitles.base-values',
}

/**
 * A section of «Erweitert» (KAN-910 criterion 24, artboard «Firmendaten»): the layout owns the
 * page — «← Erweitert», the section's name as the one title, one subtitle — and the section's
 * own screen follows. The breadcrumb reads Verwaltung › Erweitert › section, «Erweitert» a link
 * back to the overview (criterion 37): unlike a tab's menu it is a page of its own.
 *
 * Which section this is, is read from the address (`shared/administrationMenus.ts`).
 */
export function AdvancedSectionLayout() {
  const { t } = useTranslation()
  const { pathname } = useLocation()
  const section = advancedSectionAt(pathname)
  useSetBreadcrumb(
    section
      ? [t('shell.nav.administration'), { label: t(ADVANCED_MENU.labelKey), href: ADVANCED_MENU.path }, t(section.labelKey)]
      : null,
  )
  if (!section) return <Outlet />

  return (
    <Stack gap="md">
      <div>
        <Link
          to={ADVANCED_MENU.path}
          style={{
            display: 'inline-flex',
            alignItems: 'center',
            gap: 6,
            marginBottom: 6,
            fontSize: 13,
            fontWeight: 500,
            color: slate[6],
            textDecoration: 'none',
          }}
        >
          <ArrowLeft size={16} aria-hidden="true" />
          {t(ADVANCED_MENU.labelKey)}
        </Link>
        <PageTitle>{t(section.labelKey)}</PageTitle>
        <Text c="dimmed" fz="sm">
          {t(SUBTITLE_KEYS[section.id])}
        </Text>
      </div>
      <Outlet />
    </Stack>
  )
}
