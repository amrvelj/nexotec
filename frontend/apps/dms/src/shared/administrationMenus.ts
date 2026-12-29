import {
  Building2,
  Cable,
  FileArchive,
  FileImage,
  Handshake,
  Hash,
  Headset,
  Languages,
  ListChecks,
  Mail,
  Palette,
  Plug,
  ShieldCheck,
  ShieldUser,
  Siren,
  SlidersHorizontal,
  Sparkles,
  Store,
  Wrench,
} from 'lucide-react'
import type { NavIcon } from '@nexotec/ui-kit'

/**
 * The menus of «Verwaltung» (Dealer Administration, revision 1.3; KAN-910
 * criteria 13 to 17 and 21): one place says which menus there are, in which order,
 * and which tabs each holds. The sidebar and its entitlement filter
 * (`layout/DmsShell.tsx`, `layout/navEntitlements.ts`) and the page every menu
 * is (`modules/admin/pages/administration/AdministrationMenuLayout.tsx`) read it; `App.tsx`
 * routes each tab, which `architecture/administration-menu-routes.test.ts`
 * holds to this table. The last menu, «Erweitert», holds sections instead of tabs
 * (`ADVANCED_MENU` below). The menus of the group «Nexotec» follow the same
 * shape (`NEXOTEC_MENUS`).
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
  /** Shown in the tab bar to platform staff only. */
  staffOnly?: boolean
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
      { id: 'working-time', labelKey: 'shell.nav.workingTime' },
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
    tabs: [
      { id: 'publishing', labelKey: 'shell.nav.publishing', module: 'sales' },
      // KAN-1628 (FR-I-14): the Betrieb's own settings for its stock; Stock is licensed with `sales`.
      { id: 'stock', labelKey: 'shell.nav.stockSettings', module: 'sales' },
      // KAN-1435 (FR-A-67): the Betrieb's own deductions; valuations are licensed with `sales`.
      { id: 'valuations', labelKey: 'shell.nav.valuations', module: 'sales' },
    ],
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

/**
 * «Erweitert» (KAN-910 criterion 21, D-A-43), the last menu: what is set up once and rarely
 * changed. Not tabs but an overview of cards under four headings
 * (`modules/admin/pages/administration/AdvancedPage.tsx`), each opening the section's own page
 * (`AdvancedSectionLayout.tsx`). A section's id is its address below the menu's — a contract
 * like a tab's. The headings and the cards' lines are texts of the overview (part `admin`),
 * found by id; the names stand here, because the sidebar and the breadcrumb use them.
 */
export type AdvancedSectionId =
  | 'setup'
  | 'company-data'
  | 'security'
  | 'number-ranges'
  | 'export'
  | 'support-sessions'
  | 'branding'
  | 'letterhead'
  | 'integrations'
  | 'mail'
  | 'ai'
  | 'base-values'

export interface AdvancedSection {
  id: AdvancedSectionId
  labelKey: string
  icon: NavIcon
  /** The entitlement the section belongs to; none = every Betrieb. */
  module?: string
}

export interface AdvancedGroup {
  id: 'business' | 'documents' | 'connections' | 'workshop'
  sections: readonly AdvancedSection[]
}

export const ADVANCED_GROUPS: readonly AdvancedGroup[] = [
  {
    id: 'business',
    sections: [
      { id: 'setup', labelKey: 'shell.nav.setup', icon: ListChecks },
      { id: 'company-data', labelKey: 'shell.nav.companyData', icon: Building2 },
      { id: 'security', labelKey: 'shell.nav.security', icon: ShieldCheck },
      { id: 'number-ranges', labelKey: 'shell.nav.numberRanges', icon: Hash },
      { id: 'export', labelKey: 'shell.nav.dataExport', icon: FileArchive },
      { id: 'support-sessions', labelKey: 'shell.nav.supportSessions', icon: Headset },
    ],
  },
  {
    id: 'documents',
    sections: [
      { id: 'branding', labelKey: 'shell.nav.branding', icon: Palette },
      { id: 'letterhead', labelKey: 'shell.nav.letterhead', icon: FileImage },
    ],
  },
  {
    id: 'connections',
    sections: [
      { id: 'integrations', labelKey: 'shell.nav.integrations', icon: Plug },
      { id: 'mail', labelKey: 'shell.nav.contactMail', icon: Mail },
      { id: 'ai', labelKey: 'shell.nav.aiTexts', icon: Sparkles },
    ],
  },
  {
    id: 'workshop',
    sections: [{ id: 'base-values', labelKey: 'shell.nav.baseValues', icon: SlidersHorizontal, module: 'aftersales' }],
  },
]

export const ADVANCED_SECTIONS: readonly AdvancedSection[] = ADVANCED_GROUPS.flatMap((group) => group.sections)

export const ADVANCED_MENU = {
  id: 'advanced',
  path: '/administration/advanced',
  labelKey: 'shell.nav.advanced',
  icon: SlidersHorizontal,
} as const

/** The entries of the sidebar's group «Verwaltung», in their order: at most five (FR-A-60). */
export const ADMINISTRATION_ENTRIES: readonly { id: string; path: string; labelKey: string; icon: NavIcon }[] = [
  ...ADMINISTRATION_MENUS,
  ADVANCED_MENU,
]

export const advancedSectionPath = (section: { id: AdvancedSectionId }) => `${ADVANCED_MENU.path}/${section.id}`

/** The section an address belongs to, a page beneath it included. */
export function advancedSectionAt(pathname: string): AdvancedSection | undefined {
  return ADVANCED_SECTIONS.find((section) => {
    const path = advancedSectionPath(section)
    return pathname === path || pathname.startsWith(`${path}/`)
  })
}

/** The headings and cards a Betrieb with these entitlements uses; a heading without a card is left out (criterion 21). */
export const entitledAdvancedGroups = (entitlements: readonly string[]): readonly AdvancedGroup[] =>
  ADVANCED_GROUPS.map((group) => ({
    ...group,
    sections: group.sections.filter((section) => section.module === undefined || entitlements.includes(section.module)),
  })).filter((group) => group.sections.length > 0)

/**
 * The menus of «Nexotec», platform staff's own group (KAN-910 criterion 31), that hold tabs —
 * the same page as a menu of «Verwaltung». The reference lists are the one tab every user reads
 * (KAN-471): a dealer user who opens the address sees no other tab.
 */
export const NEXOTEC_MENUS: readonly AdministrationMenu[] = [
  {
    id: 'dealerships',
    path: '/platform/dealerships',
    labelKey: 'shell.nav.dealerships',
    subtitleKey: 'shell.menuSubtitles.dealerships',
    icon: Store,
    tabs: [
      // KAN-914 (criterion 13): every Betrieb, and the way into its Verwaltung.
      { id: 'all', labelKey: 'shell.nav.allDealerships', staffOnly: true },
      { id: 'onboarding', labelKey: 'shell.nav.onboarding', staffOnly: true },
      { id: 'offboarding', labelKey: 'shell.nav.offboarding', staffOnly: true },
      { id: 'account-recovery', labelKey: 'shell.nav.accountRecovery', staffOnly: true },
    ],
  },
  {
    id: 'content',
    path: '/platform/content',
    labelKey: 'shell.nav.content',
    subtitleKey: 'shell.menuSubtitles.content',
    icon: Languages,
    tabs: [
      { id: 'translations', labelKey: 'shell.nav.translations', staffOnly: true },
      { id: 'reference', labelKey: 'shell.nav.referenceData' },
      { id: 'legal-documents', labelKey: 'shell.nav.legalDocuments', staffOnly: true },
    ],
  },
]

export const [DEALERSHIPS_MENU, CONTENT_MENU] = NEXOTEC_MENUS
export const [ALL_DEALERSHIPS_TAB] = DEALERSHIPS_MENU.tabs

/** The entries of the sidebar's group «Nexotec», in their order. One without tabs is a page of its own. */
export const NEXOTEC_ENTRIES: readonly { id: string; path: string; labelKey: string; icon: NavIcon }[] = [
  DEALERSHIPS_MENU,
  { id: 'platform-users', path: '/platform/users', labelKey: 'shell.nav.platformUsers', icon: ShieldUser },
  { id: 'providers', path: '/platform/providers', labelKey: 'shell.nav.providers', icon: Cable },
  CONTENT_MENU,
  { id: 'platform-status', path: '/platform/status', labelKey: 'shell.nav.platformStatus', icon: Siren },
]

/** The menu with tabs an address belongs to, and the name of its group (the breadcrumb's first segment). */
export function administrationMenuAt(pathname: string): { menu: AdministrationMenu; groupLabelKey: string } | undefined {
  const holds = ({ path }: AdministrationMenu) => pathname === path || pathname.startsWith(`${path}/`)
  const menu = ADMINISTRATION_MENUS.find(holds)
  if (menu) return { menu, groupLabelKey: 'shell.nav.administration' }
  const ofNexotec = NEXOTEC_MENUS.find(holds)
  return ofNexotec && { menu: ofNexotec, groupLabelKey: 'shell.productName' }
}
