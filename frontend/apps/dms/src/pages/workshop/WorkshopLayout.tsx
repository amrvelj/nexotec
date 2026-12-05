import { Stack, Text, Title } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { Link, Outlet, useLocation } from 'react-router-dom'
import { LinkTabs, useSetBreadcrumb } from '@nexotec/ui-kit'
import { WORKSHOP_TABS, workshopTabPath } from './workshopTabs'

/**
 * Verwaltung › Werkstatt (Dealer Administration, revision 1.3; KAN-910
 * criteria 13 to 15, built for this one menu by KAN-963 on Anto's ruling of
 * 2026-12-04): the layout owns the page — the menu's name as the one title, one
 * subtitle line, the tabs, then the tab's own screen, at full width. Each tab
 * is a page with its own address, so the tabs are links (`LinkTabs`,
 * ADR-266), the shown one `aria-current="page"`. The breadcrumb reads
 * group › menu › tab; the browser's tab is titled by its last segment.
 */
export function WorkshopLayout() {
  const { t } = useTranslation()
  const location = useLocation()
  // A trailing slash is the same page (React Router matches it): the tab stays marked.
  const pathname = location.pathname.replace(/\/+$/, '')
  const active = WORKSHOP_TABS.find((tab) => pathname === workshopTabPath(tab.id))
  useSetBreadcrumb([
    t('shell.nav.administration'),
    t('workshopAdmin.title'),
    ...(active ? [t(active.labelKey)] : []),
  ])

  return (
    <Stack gap="md">
      <div>
        <Title order={2}>{t('workshopAdmin.title')}</Title>
        <Text c="dimmed" fz="sm">
          {t('workshopAdmin.subtitle')}
        </Text>
      </div>
      <LinkTabs
        label={t('workshopAdmin.title')}
        tabs={WORKSHOP_TABS.map((tab) => ({ href: workshopTabPath(tab.id), label: t(tab.labelKey) }))}
        activeHref={active ? workshopTabPath(active.id) : ''}
        linkComponent={Link}
      />
      <Outlet />
    </Stack>
  )
}
