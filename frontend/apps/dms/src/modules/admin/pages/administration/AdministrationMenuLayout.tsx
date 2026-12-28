import { Stack, Text, Title } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { Link, Navigate, Outlet, useLocation } from 'react-router-dom'
import { LinkTabs, PageTitle, useSetBreadcrumb } from '@nexotec/ui-kit'
import { isPlatformStaff } from '../../../../auth/administrationAccess'
import { useAuth } from '../../../../auth/AuthContext'
import { administrationMenuAt, administrationTabPath, entitledTabs } from '../../../../shared/administrationMenus'
import { useAdministeredDealership } from '../../../../shared/useAdministeredDealership'
import { useWayOutWithoutModule } from '../../../../shared/useWayOutWithoutModule'

/**
 * A menu of «Verwaltung» (Dealer Administration, revision 1.3; KAN-910
 * criteria 13 to 17, ADR-266): the layout owns the page — the menu's name as
 * the one title, one subtitle line, the tabs, then the tab's own screen, at
 * full width. Each tab is a page with its own address, so the tabs are links
 * (`LinkTabs`), the shown one `aria-current="page"`. A menu with one tab
 * shows no tab bar but the tab's name as the section heading. The breadcrumb
 * reads group › menu › tab; the browser's tab is titled by its last segment.
 *
 * One component for every menu, those of «Nexotec» too (criterion 31): which one
 * this is, is read from the address (`shared/administrationMenus.ts`). A tab that
 * is platform staff's alone is not offered to anyone else (criterion 32). A tab whose
 * module the Betrieb does not have is left (KAN-1655).
 *
 * The page is a column that fills the window, so a tab that is a process
 * («Betrieb aufnehmen») has its bar at the window's foot (ADR-378).
 */
export function AdministrationMenuLayout() {
  const { t } = useTranslation()
  const location = useLocation()
  const { entitlements } = useAdministeredDealership()
  const isStaff = isPlatformStaff(useAuth().user)
  // A trailing slash is the same page (React Router matches it): the tab stays marked.
  const pathname = location.pathname.replace(/\/+$/, '')
  const { menu, groupLabelKey = '' } = administrationMenuAt(pathname) ?? {}
  const active = menu?.tabs.find((tab) => {
    const path = administrationTabPath(menu, tab)
    return pathname === path || pathname.startsWith(`${path}/`)
  })
  // A page beneath a tab (a location's detail) names itself: null leaves its breadcrumb alone.
  const beneathTab = menu && active && pathname !== administrationTabPath(menu, active)
  useSetBreadcrumb(
    !menu || beneathTab ? null : [t(groupLabelKey), t(menu.labelKey), ...(active ? [t(active.labelKey)] : [])],
  )
  const wayOut = useWayOutWithoutModule(active?.module)
  if (!menu) return <Outlet />
  if (wayOut) return <Navigate to={wayOut} replace />

  const tabs = entitledTabs(menu, entitlements).filter((tab) => isStaff || !tab.staffOnly)
  return (
    <Stack gap="md" style={{ minHeight: '100%' }}>
      <div>
        {/* KAN-946: a page beneath a tab has its own `h1`, the record's name. */}
        <PageTitle order={beneathTab ? 2 : 1}>{t(menu.labelKey)}</PageTitle>
        <Text c="dimmed" fz="sm">
          {t(menu.subtitleKey)}
        </Text>
      </div>
      {tabs.length > 1 ? (
        <LinkTabs
          label={t(menu.labelKey)}
          tabs={tabs.map((tab) => ({ href: administrationTabPath(menu, tab), label: t(tab.labelKey) }))}
          activeHref={active ? administrationTabPath(menu, active) : ''}
          linkComponent={Link}
        />
      ) : (
        active && <Title order={2} size="h3">{t(active.labelKey)}</Title>
      )}
      <Outlet />
    </Stack>
  )
}
