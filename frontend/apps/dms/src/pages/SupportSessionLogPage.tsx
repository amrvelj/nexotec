import { SupportSessionLogGrid } from '../components/supportSessions/SupportSessionLogGrid'
import { useAdministeredDealership } from '../shared/useAdministeredDealership'

/**
 * KAN-221 PR-6 — Verwaltung › Erweitert › Support-Sitzungen (FR-A-15; the
 * PRD's matrix row «Support-session log»): every session Nexotec staff held
 * in the active Betrieb, running or over, newest first. The manager reads it
 * (`support_session_log`); anyone else is told so by the API's refusal (A-RULE-7) —
 * and the «Verwaltung» group and its screens are the Betriebs-Admin's and platform staff's (KAN-910, D-A-45), anyone else gets the refusal page.
 */
export function SupportSessionLogPage() {
  const { dealershipId } = useAdministeredDealership()
  if (!dealershipId) return null
  return <SupportSessionLogGrid gridKey="supportSessionLog" path={`/dealerships/${dealershipId}/support-sessions`} />
}
