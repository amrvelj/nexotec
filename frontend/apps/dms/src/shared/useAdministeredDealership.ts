import { useAuth } from '../auth/AuthContext'

/**
 * The Betrieb being administered (KAN-910 criterion 18): every Verwaltung
 * layout and every page and section inside it read it here, never
 * `activeDealership` themselves (`architecture/administered-dealership.test.ts`).
 * Today it is the active Betrieb — all writes need switching to it (ADR-014).
 * `dealershipId` is `''` until a Betrieb is active; a query waits for `ready`.
 * `entitlements` are that Betrieb's modules.
 */
export function useAdministeredDealership(): { dealershipId: string; ready: boolean; entitlements: readonly string[] } {
  const { activeDealership, entitlements } = useAuth()
  const dealershipId = activeDealership?.id ?? ''
  return { dealershipId, ready: dealershipId !== '', entitlements }
}
