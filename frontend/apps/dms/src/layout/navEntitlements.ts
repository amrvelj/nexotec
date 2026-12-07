import type { NavGroupConfig } from '@nexotec/ui-kit'

// Which nav entries belong to a module entitlement (KAN-198, D-A-04). An
// entry whose module the active dealership is not licensed for is left out —
// presentation only: the API's 404 is the boundary, this keeps a workshop
// from seeing a stock screen it cannot use (D-A-10). Entries without a module
// stay. Which groups a user sees at all — «Verwaltung» for the Betriebs-Admin
// and platform staff, «Nexotec» for staff — is decided in `DmsShell`'s
// `buildNavGroups` (KAN-910, D-A-45; Risk R-4 as re-ruled 2026-12-02): hiding is
// presentation there too, never a permission.
const NAV_MODULE_BY_HREF: Record<string, string> = {
  '/sales': 'sales',
  '/valuations': 'sales',
  '/stock': 'sales',
  // KAN-225: the publishing profile feeds the website, which only lists stock.
  '/administration/publishing': 'sales',
  '/aftersales': 'aftersales',
  // KAN-809: the planner is Aftersales' (its API 404s without the module).
  '/planner': 'aftersales',
  // KAN-963: the menu «Werkstatt» — labour rates (KAN-806), the service catalogue (KAN-818),
  // the planner's resources (KAN-808) and Parts' settings are all the Aftersales module's
  // (their APIs 404 without it).
  '/administration/workshop': 'aftersales',
  // KAN-963 (ADR-258): «Teile» is Aftersales' area; the switch «Parts» only adds shelf work.
  '/parts': 'aftersales',
  '/finance': 'finance',
  '/reporting': 'reporting',
}

export function filterNavGroupsByEntitlements(groups: NavGroupConfig[], entitlements: readonly string[]): NavGroupConfig[] {
  return groups
    .map((group) => ({
      ...group,
      items: group.items.filter((item) => {
        const module = NAV_MODULE_BY_HREF[item.href]
        return module === undefined || entitlements.includes(module)
      }),
    }))
    .filter((group) => group.items.length > 0)
}
