import { LEGAL_ACCEPTANCE_ROUTE } from '../routes/LegalAcceptancePrompt'

/** What stays open beside a customer's Betrieb. Everything else is Nexotec's own tenant: a new screen is refused
 * until it is named here (the test walks the route table). */
const OFFERED = [
  '/administration',
  '/platform',
  '/account',
  '/notifications', // the person's own inbox: the bell stands in the shell all the while
  '/status',
  // Where a provider sends the browser back to a Verwaltung or an account page (KAN-215, KAN-776).
  '/mail-link/callback',
  '/business-profile-link/callback',
  // Old addresses that lead to «Nexotec» (FR-A-57).
  '/settings/reference',
  '/integrations',
]

export function isOfferedWhileOpen(pathname: string): boolean {
  // As the router reads an address: in any case, with or without a slash at its end.
  const path = pathname.toLowerCase().replace(/\/+$/, '')
  // Nexotec's own terms, whatever the address says.
  if (path === LEGAL_ACCEPTANCE_ROUTE) return false
  return OFFERED.some((prefix) => path === prefix || path.startsWith(`${prefix}/`))
}
