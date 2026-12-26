import { expect, type Page } from '@playwright/test'
import { contact } from '../src/test/fixtures'
import { serveStaffSession, test } from './fixtures'

// KAN-1207 (UIR-04): Contact 360's four collection tabs on the toolbar line in a real browser — «Alle» with the
// tab's count, «Filter», «Ansicht» and refresh, no search box; the grids' headings carry the filter sign.
// `KAN1207_SHOTS=<dir>` also writes the ticket's screenshots.

const vehicle = (id: string, vin: string, make: string, model: string) => ({ id, vin, vehicleNumber: null, make, model, modelYear: 2021, trim: null })
const VEHICLES = [
  {
    id: 'p1', contactId: 'c1', vehicleId: 'v1', role: 'owner', effectiveFrom: '2025-03-01T00:00:00Z', effectiveTo: null,
    vehicle: vehicle('v1', 'WVWZZZ1JZXW000001', 'Volkswagen', 'Golf'), otherParties: [{ contactId: 'c2', role: 'driver', displayName: 'Laura Muster' }],
    stockItem: null, createdAt: '2025-03-01T00:00:00Z', updatedAt: '2025-03-01T00:00:00Z',
  },
  {
    id: 'p2', contactId: 'c1', vehicleId: 'v2', role: 'keeper', effectiveFrom: '2024-01-01T00:00:00Z', effectiveTo: '2025-02-01T00:00:00Z',
    vehicle: vehicle('v2', 'TMBJJ7NE5L0123456', 'Skoda', 'Octavia'), otherParties: [], stockItem: null,
    createdAt: '2024-01-01T00:00:00Z', updatedAt: '2024-01-01T00:00:00Z',
  },
]
const EXTERNAL_IDS = [
  { id: 'x1', contactId: 'c1', systemName: 'Salesforce', externalId: 'SF-0042', createdAt: '2026-01-01T00:00:00Z', updatedAt: '2026-01-01T00:00:00Z' },
  { id: 'x2', contactId: 'c1', systemName: 'AMAG Leasing', externalId: 'AL-7781', createdAt: '2026-02-01T00:00:00Z', updatedAt: '2026-02-01T00:00:00Z' },
]
const OFFER = {
  id: 'o1', offerNumber: 'O-000001', status: 'open', contactId: 'c1', contactLabel: 'Anna Muster', vehicleLabel: 'VW Golf',
  grossPrice: '32000.00', margin: null, updatedAt: '2026-02-01T10:00:00Z',
}
const CONTRACT = {
  id: 'k1', contractNumber: 'C-000001', offerId: null, status: 'confirmed', contactId: 'c1', contactLabel: 'Anna Muster',
  vehicleLabel: 'Audi A3', grossPrice: '41000.00', margin: null, updatedAt: '2026-03-01T10:00:00Z',
}
const audit = (id: string, action: string, actorId: string | null, createdAt: string) => ({
  id, entityType: 'contact', entityId: 'c1', tenantId: 'group-1', action, actorId, before: null, after: null, reason: null, createdAt,
})
const HISTORY = [audit('e1', 'create', null, '2026-01-05T09:00:00Z'), audit('e2', 'update', 'user-beat', '2026-02-10T09:00:00Z')]

async function serve(page: Page) {
  await serveStaffSession(page)
  // Registered after the session's: answered first.
  await page.route('**/v1/contacts/c1', (route) => route.fulfill({ json: contact({ id: 'c1' }) }))
  await page.route('**/v1/contacts/c1/vehicles**', (route) => route.fulfill({ json: { items: VEHICLES } }))
  await page.route('**/v1/contacts/c1/external-ids**', (route) => route.fulfill({ json: { items: EXTERNAL_IDS } }))
  await page.route('**/v1/contacts/c1/audit-log**', (route) =>
    route.fulfill({ json: { items: HISTORY, nextCursor: null, labels: { 'user-beat': 'Beat Meier' } } }),
  )
  await page.route('**/v1/sales/offers?**', (route) => route.fulfill({ json: { items: [OFFER], nextCursor: null, total: 1, totalIsEstimate: false } }))
  await page.route('**/v1/sales/contracts?**', (route) => route.fulfill({ json: { items: [CONTRACT], nextCursor: null, total: 1, totalIsEstimate: false } }))
}

async function shot(page: Page, name: string) {
  if (process.env.KAN1207_SHOTS) await page.screenshot({ path: `${process.env.KAN1207_SHOTS}/${name}.png` })
}

const TABS = [
  { tab: 'vehicles', first: 'WVWZZZ1JZXW000001', count: 2, headings: ['VIN', 'Fahrzeug', 'Rolle'] },
  { tab: 'offersContracts', first: 'O-000001', count: 2, headings: [] as string[] },
  { tab: 'external-ids', first: 'SF-0042', count: 2, headings: ['System', 'Externe ID'] },
  { tab: 'history', first: 'Beat Meier', count: 2, headings: [] as string[] },
] as const

for (const { tab, first, count, headings } of TABS) {
  test(`/contacts/c1?tab=${tab} at 1440 px: the tab on the toolbar line, no search box`, async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 })
    await serve(page)
    await page.goto(`/contacts/c1?tab=${tab}`)
    await expect(page.getByText(first).first()).toBeVisible()
    const toolbar = page.locator('[data-grid-toolbar]')
    await expect(toolbar).toHaveCount(1)
    await expect(toolbar.getByRole('button', { name: new RegExp(`^Alle, ${count}\\b`) })).toBeVisible()
    await expect(toolbar.locator('input')).toHaveCount(0)
    await expect(toolbar.getByRole('button', { name: 'Filter', exact: true })).toBeVisible()
    await expect(toolbar.getByRole('button', { name: 'Ansicht', exact: true })).toBeVisible()
    for (const column of headings) {
      await expect(page.getByRole('button', { name: `Filtern, sortieren, ausblenden: ${column}`, exact: true })).toBeAttached()
    }
    await shot(page, `kan1207-contact-${tab}-1440`)
  })
}

test('/contacts/c1?tab=vehicles: a link\'s «Rolle ist Halter» narrows, «Alle» keeps counting', async ({ page }) => {
  await page.setViewportSize({ width: 1600, height: 900 })
  await serve(page)
  const filters = JSON.stringify([{ id: 'p', fieldId: 'role', type: 'select', condition: 'is', value: 'keeper' }])
  await page.goto(`/contacts/c1?tab=vehicles&vehiclesFilters=${encodeURIComponent(filters)}`)
  await expect(page.getByText('TMBJJ7NE5L0123456')).toBeVisible()
  await expect(page.getByText('WVWZZZ1JZXW000001')).toHaveCount(0)
  await expect(page.locator('[data-grid-toolbar]').getByRole('button', { name: /^Alle, 2\b/ })).toBeVisible()
  await shot(page, 'kan1207-contact-vehicles-filtered-1600')
})
