import { readFileSync } from 'node:fs'

import { expect, type Page } from '@playwright/test'
import { serveStaffSession, test } from './fixtures'

// KAN-946: a grid's columns without a width of their own shared the window equally — on Verwaltung › Standorte
// «Hauptsitz Zürich» was cut beside a code of two letters, on the vehicle register the model and the variant were.
// Each now starts from the width its content needs. `KAN946_SHOTS=<dir>` also writes the screenshots.

const GRID_SCHEMAS = JSON.parse(readFileSync(new URL('../src/api/gridSchemas.json', import.meta.url), 'utf8')) as Record<
  string,
  unknown
>

const site = (id: string, name: string, code: string, street: string, postal: string, city: string, types: string[]) => ({
  id, dealershipId: 'dealership-1', name, code, locationTypes: types, addressStreet: street, addressPostalCode: postal,
  addressLocality: city, addressCanton: 'ZH', addressCountry: 'CH', phone: '+41 44 123 45 67', contactPerson: null, email: null,
  leadEmail: null, geoLat: null, geoLng: null, holidayCalendarId: null, letterheadAddressOverride: null, isActive: true,
  validFrom: null, validTo: null, createdAt: '2026-01-01T00:00:00Z', updatedAt: '2026-12-01T10:00:00Z', version: 1,
})
const SITES = [
  site('l-1', 'Hauptsitz Zürich', 'ZH', 'Seestrasse 12', '8002', 'Zürich', ['showroom', 'workshop']),
  site('l-2', 'Filiale Winterthur', 'WI', 'Technikumstrasse 3', '8400', 'Winterthur', ['workshop']),
]

const VEHICLE = {
  catalogueMatchStatus: 'matched', catalogueVariantId: null, createdAt: '2026-01-01T00:00:00Z', firstRegistrationDate: '2021-03-01',
  identifierKind: 'vin', mergedIntoVehicleId: null, mileage: 48500, stammnummer: '123.456.789', typeApprovalNumber: '1KB123',
  updatedAt: '2026-01-01T00:00:00Z', vehicleStatus: 'active', version: 1,
}
const VEHICLES = [
  { ...VEHICLE, id: 'v1', vehicleNumber: 'F-000001', vin: 'WVWZZZ1KZAW000001', make: 'Volkswagen', model: 'Golf', variant: 'Golf 2.0 TSI GTI DSG', plate: 'ZH 348117' },
  { ...VEHICLE, id: 'v2', vehicleNumber: 'F-000002', vin: 'TMBJR7NX0RY000002', make: 'Škoda', model: 'Octavia Combi', variant: 'Octavia Combi 2.0 TDI', plate: 'BE 12345' },
]

async function serve(page: Page) {
  await serveStaffSession(page, { writableCapabilities: ['locations'] })
  // Registered after the session's: answered first.
  await page.route('**/v1/dealerships/*/locations', (route) => route.fulfill({ json: { items: SITES } }))
  await page.route('**/v1/holiday-calendars', (route) => route.fulfill({ json: { items: [] } }))
  await page.route('**/v1/vehicle-mdm/grid-schema', (route) => route.fulfill({ json: GRID_SCHEMAS['/v1/vehicle-mdm/search'] }))
  await page.route('**/v1/vehicle-mdm/search?**', (route) =>
    route.fulfill({
      json: { resolved: null, pickerCandidates: [], filtered: { items: VEHICLES, nextCursor: null, total: VEHICLES.length, totalIsEstimate: false } },
    }),
  )
}

/** The grid's columns: heading, width, and the first value of it that is cut. */
async function columns(page: Page): Promise<{ heading: string; width: number; cut: string | null }[]> {
  return page.evaluate(() => {
    const rows = Array.from(document.querySelectorAll('[role="row"]'))
      .map((row) => Array.from(row.querySelectorAll<HTMLElement>('[role="cell"]')))
      .filter((cells) => cells.length > 0)
    return Array.from(document.querySelectorAll('[role="columnheader"]')).map((head, i) => {
      const cut = rows
        .map((cells) => cells[i])
        .find((cell) => Array.from(cell.querySelectorAll<HTMLElement>('[data-dg-cell-text]')).some((e) => e.scrollWidth > e.clientWidth + 1))
      return {
        heading: (head.textContent ?? '').trim(),
        width: Math.round(head.getBoundingClientRect().width),
        cut: cut ? (cut.textContent ?? '') : null,
      }
    })
  })
}

for (const [path, first] of [['/administration/business/locations', 'Hauptsitz Zürich'], ['/vehicles', 'F-000001']] as const) {
  for (const width of [1440, 1920]) {
    test(`${path} at ${width} px: no value is cut beside an emptier column`, async ({ page }) => {
      await page.setViewportSize({ width, height: 900 })
      await serve(page)
      await page.goto(path)
      await expect(page.getByText(first, { exact: true }).first()).toBeVisible()
      const found = await columns(page)
      if (process.env.KAN946_SHOTS) await page.screenshot({ path: `${process.env.KAN946_SHOTS}/kan946-widths${path.replaceAll('/', '-')}-${width}.png` })
      // Only a value wider than the 240 px a column holds open may end in «…»: an address in a full window.
      expect(found.filter((column) => column.cut !== null && column.width < 239)).toEqual([])
    })
  }
}

test('a window with room for everything cuts nothing, the longest value included', async ({ page }) => {
  await page.setViewportSize({ width: 2400, height: 900 })
  await serve(page)
  await page.goto('/administration/business/locations')
  await expect(page.getByText('Hauptsitz Zürich').first()).toBeVisible()
  const found = await columns(page)
  expect(found.filter((column) => column.cut !== null)).toEqual([])
  const width = (heading: string) => found.find((column) => column.heading === heading)!.width
  expect(width('Adresse')).toBeGreaterThan(width('Kürzel') + 100)
})

test('the heading and every cell of a column stand on one line, scrolled sideways too', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  await serve(page)
  await page.goto('/administration/business/locations')
  await expect(page.getByText('Hauptsitz Zürich').first()).toBeVisible()
  const offsets = await page.evaluate(() => {
    const [head, ...rows] = Array.from(document.querySelectorAll('[role="row"]')).map((row) =>
      Array.from(row.querySelectorAll('[role="columnheader"], [role="cell"]')).map((cell) => Math.round(cell.getBoundingClientRect().left)),
    )
    return rows.map((row) => row.map((left, i) => left - head[i]))
  })
  expect(offsets.length).toBeGreaterThan(0)
  expect(offsets.flat().filter((offset) => Math.abs(offset) > 1)).toEqual([])
})
