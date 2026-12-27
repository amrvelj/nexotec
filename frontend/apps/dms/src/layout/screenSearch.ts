import type { GlobalSearchGroup, GlobalSearchResultItem } from '@nexotec/ui-kit'
import {
  ADMINISTRATION_MENUS,
  administrationTabPath,
  ADVANCED_MENU,
  advancedSectionPath,
  entitledAdvancedGroups,
  entitledTabs,
  NEXOTEC_ENTRIES,
  NEXOTEC_MENUS,
} from '../shared/administrationMenus'

// KAN-910 criterion 33 (ADR-NEW-910-b): the global search finds a screen of «Verwaltung» or «Nexotec» by its name —
// a menu, a tab, a section of «Erweitert» — in the language of the UI. It asks no server: the names
// come from the table the sidebar reads, and a user finds the screens the sidebar shows them, no
// other (presentation, like the menus: every endpoint keeps its own matrix row).

/** Whose screens may be found, and which modules the Betrieb has. */
export interface ScreenAudience {
  /** The Betriebs-Admin of the active Betrieb, or platform staff (`useMayAdministerBetrieb`). */
  mayAdminister: boolean
  isStaff: boolean
  entitlements: readonly string[]
}

interface Screen {
  href: string
  labelKey: string
  /** The menu a tab or a section belongs to. */
  menuLabelKey?: string
}

const MOST_PER_GROUP = 5

/** Compared without case and accents: «securite» finds «Sécurité». */
const plain = (text: string) => text.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase().trim()

function administrationScreens(entitlements: readonly string[]): Screen[] {
  const menus = ADMINISTRATION_MENUS.flatMap((menu) => {
    const tabs = entitledTabs(menu, entitlements)
    if (tabs.length === 0) return []
    return [
      { href: menu.path, labelKey: menu.labelKey },
      ...tabs.map((tab) => ({ href: administrationTabPath(menu, tab), labelKey: tab.labelKey, menuLabelKey: menu.labelKey })),
    ]
  })
  const sections = entitledAdvancedGroups(entitlements).flatMap((group) => group.sections)
  return [
    ...menus,
    { href: ADVANCED_MENU.path, labelKey: ADVANCED_MENU.labelKey },
    ...sections.map((section) => ({ href: advancedSectionPath(section), labelKey: section.labelKey, menuLabelKey: ADVANCED_MENU.labelKey })),
  ]
}

const nexotecScreens = (): Screen[] => [
  ...NEXOTEC_ENTRIES.map((entry) => ({ href: entry.path, labelKey: entry.labelKey })),
  ...NEXOTEC_MENUS.flatMap((menu) =>
    menu.tabs.map((tab) => ({ href: administrationTabPath(menu, tab), labelKey: tab.labelKey, menuLabelKey: menu.labelKey })),
  ),
]

/** The screens whose name holds what was typed; the ones whose name begins with it first, then in the menus' order. */
function named(query: string, screens: readonly Screen[], t: (key: string) => string): GlobalSearchResultItem[] {
  const wanted = plain(query)
  if (wanted === '') return []
  const hits = screens.map((screen) => ({ screen, label: t(screen.labelKey) })).filter(({ label }) => plain(label).includes(wanted))
  const begins = hits.filter(({ label }) => plain(label).startsWith(wanted))
  const others = hits.filter((hit) => !begins.includes(hit))
  return [...begins, ...others].slice(0, MOST_PER_GROUP).map(({ screen, label }) => ({
    id: screen.href,
    label,
    sublabel: screen.menuLabelKey && t(screen.menuLabelKey),
    href: screen.href,
  }))
}

export function findScreens(query: string, audience: ScreenAudience, t: (key: string) => string): GlobalSearchGroup[] {
  const groups: GlobalSearchGroup[] = []
  if (audience.mayAdminister) {
    groups.push({
      key: 'administration',
      label: t('shell.nav.administration'),
      items: named(query, administrationScreens(audience.entitlements), t),
    })
  }
  if (audience.isStaff) {
    groups.push({ key: 'nexotec', label: t('shell.productName'), items: named(query, nexotecScreens(), t) })
  }
  return groups.filter((group) => group.items.length > 0)
}
