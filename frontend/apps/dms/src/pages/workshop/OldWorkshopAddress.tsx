import { Navigate, useLocation } from 'react-router-dom'
import { OLD_WORKSHOP_ADDRESSES, WORKSHOP_TABS, workshopTabPath } from './workshopTabs'

/**
 * An address a Werkstatt screen had before it became a tab
 * (`/administration/labour-rates`, …): to the tab, for good, with its query
 * string and anchor (FR-A-57; KAN-910 criterion 34) — a stored notification or
 * a bookmark keeps working. Also the menu's own address, which opens its first tab.
 */
export function OldWorkshopAddress() {
  const location = useLocation()
  const tab = OLD_WORKSHOP_ADDRESSES[location.pathname.replace(/\/+$/, '')] ?? WORKSHOP_TABS[0].id
  const pathname = workshopTabPath(tab)
  return <Navigate to={{ pathname, search: location.search, hash: location.hash }} replace />
}
