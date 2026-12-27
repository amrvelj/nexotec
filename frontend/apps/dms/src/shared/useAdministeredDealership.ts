import { isPlatformStaff } from '../auth/administrationAccess'
import { useAuth } from '../auth/AuthContext'
import { useCommissioning } from './commissioning/useCommissioning'

/**
 * The Betrieb being administered (KAN-910 criterion 18): every Verwaltung
 * layout and every page and section inside it read it here, never
 * `activeDealership` themselves (`architecture/administered-dealership.test.ts`).
 * For a dealer it is the active Betrieb — all writes need switching to it (ADR-014);
 * for Nexotec staff the one they opened (KAN-914, `commissioning/`), and with none
 * open their own tenant.
 *
 * `dealershipId` is `''` until a Betrieb is active; a query waits for `ready`.
 * `entitlements` are that Betrieb's modules; `activated` is false while it is
 * still being set up (D-A-21). `byStaff`: the user works here for Nexotec, so what
 * is the Betriebs-Admin's own act is not offered (criterion 20), and once the
 * Betrieb is active a change of identity, VAT or bank needs a stated reason
 * (`needsReason`; D-A-53).
 */
export function useAdministeredDealership(): {
  dealershipId: string
  ready: boolean
  entitlements: readonly string[]
  activated: boolean
  byStaff: boolean
  needsReason: boolean
} {
  const { user, activeDealership, entitlements: ownEntitlements } = useAuth()
  const { chosen, entitlements: chosenEntitlements, status: chosenStatus } = useCommissioning()
  const dealershipId = chosen ? chosen.id : (activeDealership?.id ?? '')
  const status = chosen ? chosenStatus : activeDealership?.status
  const activated = status !== 'pending_onboarding'
  const byStaff = isPlatformStaff(user)
  return {
    dealershipId,
    ready: dealershipId !== '' && (!chosen || chosenEntitlements !== undefined),
    entitlements: chosen ? (chosenEntitlements ?? []) : ownEntitlements,
    activated,
    byStaff,
    needsReason: byStaff && activated,
  }
}
