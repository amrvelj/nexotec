import { useAuth } from '../auth/AuthContext'

/**
 * The Betrieb being administered (KAN-910 criterion 18, first used by the menu
 * «Werkstatt», KAN-963): every Verwaltung layout and the pages inside it read
 * it here, never `activeDealership.id` themselves. Today it is the active
 * Betrieb — all writes need switching to it (ADR-014). `dealershipId` is `''`
 * until a Betrieb is active; a query waits for `ready`.
 */
export function useAdministeredDealership(): { dealershipId: string; ready: boolean } {
  const { activeDealership } = useAuth()
  const dealershipId = activeDealership?.id ?? ''
  return { dealershipId, ready: dealershipId !== '' }
}
