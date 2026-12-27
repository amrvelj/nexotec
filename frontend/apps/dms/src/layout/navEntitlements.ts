import type { NavGroupConfig } from '@nexotec/ui-kit'
import type { ReadableModule } from '../api/types'
import { isModuleScreen, MODULE_SCREENS, readsScreen } from '../auth/moduleScreens'
import { ADMINISTRATION_MENUS, entitledTabs } from '../shared/administrationMenus'

// Which nav entries a session is offered. An entry of a module the active
// dealership is not licensed for is left out (KAN-198, D-A-04), and so is one
// whose screen the user's roles may not read in this Betrieb (KAN-872,
// ADR-348). Presentation only: the API's 404 and 403 are the boundary, this
// keeps a user from a menu entry that only opens a refusal (D-A-10). Entries
// without a module stay. Which groups a user sees at all — «Verwaltung» for the Betriebs-Admin
// and platform staff, «Nexotec» for staff — is decided in `DmsShell`'s
// `buildNavGroups` (KAN-910, D-A-45; Risk R-4 as re-ruled 2026-12-02): hiding is
// presentation there too, never a permission.

/** The entries still to come: no screen yet, so no reading to ask. */
const LICENCE_BY_HREF: Record<string, string> = {
  '/finance': 'finance',
  '/reporting': 'reporting',
}

/** What of the session the menus follow. */
export interface NavSession {
  entitlements: readonly string[]
  readableModules: readonly ReadableModule[]
  /** The modules of the Betrieb «Verwaltung» administers (`useAdministeredDealership`): the session's own
   * Betrieb, except for a Nexotec employee with a customer's open (KAN-914). */
  administeredEntitlements: readonly string[]
}

/** A menu of «Verwaltung» shows while the Betrieb is entitled to one of its tabs
 * (KAN-910 criterion 16, FR-A-58): which tab belongs to which module is said
 * in `shared/administrationMenus.ts`. */
function isOffered(href: string, { entitlements, readableModules, administeredEntitlements }: NavSession): boolean {
  const menu = ADMINISTRATION_MENUS.find(({ path }) => path === href)
  if (menu) return entitledTabs(menu, administeredEntitlements).length > 0
  if (isModuleScreen(href)) return entitlements.includes(MODULE_SCREENS[href].licence) && readsScreen(readableModules, href)
  const licence = LICENCE_BY_HREF[href]
  return licence === undefined || entitlements.includes(licence)
}

export function filterNavGroups(groups: NavGroupConfig[], session: NavSession): NavGroupConfig[] {
  return groups
    .map((group) => ({
      ...group,
      items: group.items.filter((item) => isOffered(item.href, session)),
    }))
    .filter((group) => group.items.length > 0)
}
