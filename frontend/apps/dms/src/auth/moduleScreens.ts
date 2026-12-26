import type { ReadableModule, ReadModule } from '../api/types'

/**
 * KAN-872 (ADR-348) — the screens of the modules a Betrieb sets reading for: the module each
 * belongs to, the permission-matrix row its first read asks, and the licence it needs. The one
 * table behind the sidebar, the route guard, the global search and a reading another module's
 * page makes, so none of them offers what the API refuses. Names only, never which role reads
 * what: the answer is the session's `readableModules`. `tests/platform/
 * test_kan872_screen_and_session.py` holds every line to `app/core/permissions.py`. A module of
 * its own without a runtime import, so test fixtures can read it.
 */
export const MODULE_SCREENS = {
  '/stock': { module: 'stock', row: 'stock_items', licence: 'sales', labelKey: 'shell.nav.inventory' },
  '/sales': { module: 'sales', row: 'sales_offers', licence: 'sales', labelKey: 'shell.nav.sales' },
  '/valuations': { module: 'valuations', row: 'valuations', licence: 'sales', labelKey: 'shell.nav.valuations' },
  '/planner': { module: 'workshop', row: 'planner', licence: 'aftersales', labelKey: 'shell.nav.planner' },
  '/aftersales': { module: 'workshop', row: 'service_orders', licence: 'aftersales', labelKey: 'shell.nav.orders' },
  // KAN-963 (ADR-258): «Teile» is Aftersales' area; the licence «Parts» only adds shelf work.
  '/parts': { module: 'workshop', row: 'parts_articles', licence: 'aftersales', labelKey: 'shell.nav.parts' },
} as const satisfies Record<string, { module: ReadModule; row: string; licence: string; labelKey: string }>

export type ModuleScreen = keyof typeof MODULE_SCREENS

export function isModuleScreen(href: string): href is ModuleScreen {
  return Object.hasOwn(MODULE_SCREENS, href)
}

/** Whether a session with these `readableModules` reads the screen: its module, and within it the
 * screen's own row — parts and the auditor read Werkstatt's orders by default, not its planner. */
export function readsScreen(readableModules: readonly ReadableModule[], screen: ModuleScreen): boolean {
  const { module, row } = MODULE_SCREENS[screen]
  const read = readableModules.find((entry) => entry.module === module)
  return read !== undefined && !(read.unreadableCapabilities ?? []).includes(row)
}
