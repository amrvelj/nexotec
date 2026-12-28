import { ADMINISTRATION_MENUS } from './administrationMenus'
import { useCommissioning } from './commissioning/useCommissioning'
import { useAdministeredDealership } from './useAdministeredDealership'

/**
 * Where a page of «Verwaltung» leads whose module the administered Betrieb does not have (KAN-1655) — a
 * switch, a bookmark, a stored link; null: it stays. The dashboard, as a module's own screens do
 * (`RequireEntitlement`); with a Betrieb Nexotec has open, the start of that Betrieb's Verwaltung, for its
 * dashboard is not staff's to see (D-A-52). Nothing is decided before the modules are known. Presentation
 * only: the 404 of the API is the boundary (FR-A-59).
 */
export function useWayOutWithoutModule(module: string | undefined): string | null {
  const { ready, entitlements } = useAdministeredDealership()
  const { chosen } = useCommissioning()
  if (module === undefined || !ready || entitlements.includes(module)) return null
  return chosen ? ADMINISTRATION_MENUS[0].path : '/'
}
