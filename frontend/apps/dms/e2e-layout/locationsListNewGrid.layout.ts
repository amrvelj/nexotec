import { expect, type Page } from '@playwright/test'
import { serveStaffSession, test } from './fixtures'

// KAN-1207 (UIR-04): Verwaltung › Standorte on the toolbar line in a real browser — no tabs (the list has no
// views), no search box (ADR-418), «Ansicht» and refresh on the grid's own card; the header's old «Spalten»
// button is gone. `KAN1207_SHOTS=<dir>` also writes the ticket's screenshots.

const site = (id: string, name: string, code: string, street: string, postal: string, city: string, canton: string, types: string[]) => ({
  id, dealershipId: 'dealership-1', name, code, locationTypes: types, addressStreet: street, addressPostalCode: postal,
  addressLocality: city, addressCanton: canton, addressCountry: 'CH', phone: '+41 44 123 45 67', contactPerson: null, email: null,
  leadEmail: null, geoLat: null, geoLng: null, holidayCalendarId: null, letterheadAddressOverride: null, isActive: true,
  validFrom: null, validTo: null, createdAt: '2026-01-01T00:00:00Z', updatedAt: '2026-12-01T10:00:00Z', version: 1,
})
const SITES = [
  site('l-1', 'Hauptsitz Zürich', 'ZH', 'Seestrasse 12', '8002', 'Zürich', 'ZH', ['showroom', 'workshop']),
  site('l-2', 'Filiale Winterthur', 'WI', 'Technikumstrasse 3', '8400', 'Winterthur', 'ZH', ['workshop']),
  site('l-3', 'Karosserie Dietikon', 'DI', 'Industriestrasse 40', '8953', 'Dietikon', 'ZH', ['body_shop']),
]

async function serve(page: Page) {
  await serveStaffSession(page)
  // Registered after the session's: answered first.
  await page.route('**/v1/dealerships/*/locations', (route) => route.fulfill({ json: { items: SITES } }))
  await page.route('**/v1/holiday-calendars', (route) => route.fulfill({ json: { items: [] } }))
}

async function shot(page: Page, name: string) {
  if (process.env.KAN1207_SHOTS) await page.screenshot({ path: `${process.env.KAN1207_SHOTS}/${name}.png` })
}

for (const width of [1440, 1600]) {
  test(`/administration/locations at ${width} px: «Ansicht» and refresh on the line, no tabs, no search box`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 })
    await serve(page)
    await page.goto('/administration/locations')
    await expect(page.getByText('Hauptsitz Zürich').first()).toBeVisible()
    await expect(page.locator('[data-grid-toolbar]')).toHaveCount(1)
    await expect(page.locator('[data-view-tab]')).toHaveCount(0)
    await expect(page.locator('[data-grid-toolbar] input')).toHaveCount(0)
    await expect(page.getByRole('button', { name: 'Ansicht', exact: true })).toBeVisible()
    await shot(page, `kan1207-locations-${width}`)
  })
}
