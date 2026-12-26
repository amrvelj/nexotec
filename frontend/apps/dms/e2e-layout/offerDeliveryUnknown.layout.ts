import { expect } from '@playwright/test'
import { serveStaffSession, test } from './fixtures'

// KAN-1547 (ADR-458): a send the provider did not answer reads «Ausgang unbekannt» on the document's
// chip of a sent offer. `KAN1547_SHOTS=<dir>` also writes the ticket's screenshot.

const OFFER = {
  id: 'o-1',
  offerNumber: 'O-000217',
  status: 'open',
  version: 2,
  vehicleLabel: 'Seat Leon 1.5 TSI',
  contactLabel: 'Giulia Bianchi',
}
const DOCUMENT = {
  id: 'd-1',
  ownerType: 'offer',
  ownerId: 'o-1',
  version: 1,
  correspondenceLanguage: 'it',
  renderedAt: '2027-01-11T08:00:00Z',
  renderedBy: null,
  lastDelivery: {
    deliveryId: 'x-1',
    channel: 'sms',
    status: 'unknown',
    sentAt: '2027-01-11T08:05:00Z',
    failureCode: 'provider_no_answer',
    providerStatus: null,
  },
}

test('a sent offer whose SMS got no answer shows «Ausgang unbekannt» on its document', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  await serveStaffSession(page)
  // Registered after the session's: answered first.
  await page.route('**/v1/sales/offers/o-1', (route) => route.fulfill({ json: OFFER }))
  await page.route('**/v1/sales/offers/o-1/documents', (route) =>
    route.fulfill({ json: { items: [DOCUMENT], nextCursor: null } }),
  )
  await page.route('**/v1/sales/documents/d-1/pdf', (route) =>
    route.fulfill({ status: 200, contentType: 'application/pdf', body: '%PDF-1.7\n%%EOF' }),
  )
  await page.goto('/sales/offers/o-1')
  await expect(page.getByText(/^Ausgang unbekannt · SMS/)).toBeVisible()
  if (process.env.KAN1547_SHOTS) await page.screenshot({ path: `${process.env.KAN1547_SHOTS}/kan1547-offer-delivery-unknown.png` })
})
