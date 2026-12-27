import { generatePath, Navigate, useLocation, useParams } from 'react-router-dom'

/**
 * An address that moved (KAN-910 criterion 34, FR-A-57): it sends the browser
 * on to the new one with its query string and anchor, replacing the history
 * entry. A parameter of the old address (`:locationId`) fills the same one in
 * `to`. Permanent — the notification inbox keeps links for 90 days, so an
 * old address keeps working as long as one may still be stored. A Verwaltung
 * menu's own address uses it too: it opens the menu's first tab.
 */
export function MovedAddress({ to }: { to: string }) {
  const { search, hash } = useLocation()
  const params = useParams()
  return <Navigate to={`${generatePath(to, params)}${search}${hash}`} replace />
}
