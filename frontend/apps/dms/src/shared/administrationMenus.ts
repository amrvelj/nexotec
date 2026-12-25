import { Building2, Handshake, Wrench } from 'lucide-react'
import type { NavIcon } from '@nexotec/ui-kit'

/**
 * The menus of «Verwaltung» (Dealer Administration, revision 1.3; KAN-910
 * criteria 13 to 17): one place says which menus there are, in which order,
 * and which tabs each holds. The sidebar and its entitlement filter
 * (`layout/DmsShell.tsx`, `layout/navEntitlements.ts`) and the page every menu
 * is (`pages/administration/AdministrationMenuLayout.tsx`) read it; `App.tsx`
 * routes each tab, which `architecture/administration-menu-routes.test.ts`
 * holds to this table.
 *
 * A menu's and a tab's address is a contract: stored notifications and the
 * setup checklist lead to it (criterion 14). `labelKey` and `subtitleKey` name
 * texts of the part `core` — the sidebar is start-up code (ADR-305). A tab
 * with a `module` belongs to that entitlement; a menu none of whose tabs the
 * Betrieb is entitled to is not shown (FR-A-58).
 */
export interface AdministrationTab {
  id: string
  labelKey: string
  /** The entitlement the tab's screen belongs to; none = every Betrieb. */
  module?: string
}

export interface AdministrationMenu {
  id: string
  path: string
  labelKey: string
  subtitleKey: string
  icon: NavIcon
  tabs: readonly AdministrationTab[]
}

export const ADMINISTRATION_MENUS: readonly AdministrationMenu[] = [
  {
    id: 'business',
    path: '/administration/business',
    labelKey: 'shell.nav.business',
    subtitleKey: 'shell.menuSubtitles.business',
    icon: Building2,
    tabs: [
      { id: 'company', labelKey: 'shell.nav.addressAndContact' },
      { id: 'locations', labelKey: 'shell.nav.locations' },
      { id: 'users', labelKey: 'shell.nav.users' },
      { id: 'read-access', labelKey: 'shell.nav.readAccess' },
      { id: 'contact-groups', labelKey: 'shell.nav.contactGroups' },
      { id: 'texts', labelKey: 'shell.nav.standardTexts' },
    ],
  },
  {
    id: 'sales',
    path: '/administration/sales',
    labelKey: 'shell.nav.sales',
    subtitleKey: 'shell.menuSubtitles.sales',
    icon: Handshake,
    // KAN-225: the publishing profile feeds the website, which only lists stock.
    tabs: [{ id: 'publishing', labelKey: 'shell.nav.publishing', module: 'sales' }],
  },
  {
    // KAN-963 (ruling 197): every tab is the Aftersales module's (its APIs 404 without it).
    id: 'workshop',
    path: '/administration/workshop',
    labelKey: 'shell.nav.workshop',
    subtitleKey: 'workshopAdmin.subtitle',
    icon: Wrench,
    tabs: [
      { id: 'labour-rates', labelKey: 'workshopAdmin.tabs.labourRates', module: 'aftersales' },
      { id: 'service-catalogue', labelKey: 'workshopAdmin.tabs.serviceCatalogue', module: 'aftersales' },
      { id: 'planner-resources', labelKey: 'workshopAdmin.tabs.plannerResources', module: 'aftersales' },
      // Parts' settings (slice 2, sections 4 and 5: S9 and S10).
      { id: 'article-groups', labelKey: 'workshopAdmin.tabs.articleGroups', module: 'aftersales' },
      { id: 'parts', labelKey: 'workshopAdmin.tabs.parts', module: 'aftersales' },
    ],
  },
]

export const administrationTabPath = (menu: AdministrationMenu, tab: AdministrationTab) => `${menu.path}/${tab.id}`

/** The tabs of a menu a Betrieb with these entitlements uses. Presentation only: the API is the boundary (FR-A-59). */
export const entitledTabs = (menu: AdministrationMenu, entitlements: readonly string[]) =>
  menu.tabs.filter((tab) => tab.module === undefined || entitlements.includes(tab.module))
