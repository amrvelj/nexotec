import { SecuritySection } from '../../components/business/SecuritySection'
import { useAdministeredDealership } from '../../../../shared/useAdministeredDealership'

/** Verwaltung › Erweitert › Sicherheit (KAN-229; KAN-910 criterion 25): the Betrieb's second
 * factor for everyone and its session policy. */
export function SecurityPage() {
  const { dealershipId } = useAdministeredDealership()
  return <SecuritySection dealershipId={dealershipId} />
}
