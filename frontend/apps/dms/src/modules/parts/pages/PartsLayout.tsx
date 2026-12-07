import { Stack } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { Link, Outlet, useLocation } from 'react-router-dom'
import { LinkTabs, useSetBreadcrumb } from '@nexotec/ui-kit'
import { PARTS_TABS, partsTabPath } from '../partsOptions'

/**
 * «Teile» (KAN-963; slice 2, decision 185): the sidebar entry's page is a tab bar whose tabs are
 * pages with their own addresses (`LinkTabs`, ADR-266), the shown one `aria-current="page"`; a tab
 * appears when its screen ships. The breadcrumb reads «Teile» › tab; each tab's page carries its
 * own title (T2 «Artikel»).
 */
export function PartsLayout() {
  const { t } = useTranslation()
  const location = useLocation()
  // A trailing slash, or a page below the tab (an article), is the same tab.
  const pathname = location.pathname.replace(/\/+$/, '')
  const active = PARTS_TABS.find((tab) => pathname === partsTabPath(tab.id) || pathname.startsWith(`${partsTabPath(tab.id)}/`))
  useSetBreadcrumb([t('shell.nav.parts'), ...(active ? [t(active.labelKey)] : [])])

  return (
    <Stack gap="md">
      <LinkTabs
        label={t('shell.nav.parts')}
        tabs={PARTS_TABS.map((tab) => ({ href: partsTabPath(tab.id), label: t(tab.labelKey) }))}
        activeHref={active ? partsTabPath(active.id) : ''}
        linkComponent={Link}
      />
      <Outlet />
    </Stack>
  )
}
