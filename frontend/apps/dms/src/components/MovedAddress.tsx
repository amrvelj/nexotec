import { Navigate, useLocation } from 'react-router-dom'

/**
 * An address that moved (KAN-910 criterion 34, FR-A-57): it sends the browser
 * on to the new one with its query string and anchor, replacing the history
 * entry. Permanent — the notification inbox keeps links for 90 days, so an
 * old address keeps working as long as one may still be stored.
 */
export function MovedAddress({ to }: { to: string }) {
  const { search, hash } = useLocation()
  return <Navigate to={`${to}${search}${hash}`} replace />
}
