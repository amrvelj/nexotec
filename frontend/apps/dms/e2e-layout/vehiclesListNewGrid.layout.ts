import { readFileSync } from 'node:fs'

import { expect, type Page } from '@playwright/test'
import { serveStaffSession, test } from './fixtures'

// KAN-1207 (UIR-04): the vehicle register on the toolbar line in a real browser — one tab «Alle» with the
// register's count, the search on the tabs' line, «Filter» and «Ansicht»; no old action bar, no views control.
// `KAN1207_SHOTS=<dir>` also writes the ticket's screenshots.

const GRID_SCHEMAS = JSON.parse(readFileSync(new URL('../src/api/gridSchemas.json', import.meta.url), 'utf8')) as Record<
  string,
  unknown
>

const VEHICLE = {
  catalogueMatchStatus: 'matched', catalogueVariantId: null, createdAt: '2026-01-01T00:00:00Z', firstRegistrationDate: '2021-03-01',
  identifierKind: 'vin', mergedIntoVehicleId: null, mileage: 48500, stammnummer: '123.456.789', typeApprovalNumber: '1KB123',
  updatedAt: '2026-01-01T00:00:00Z', vehicleStatus: 'active', version: 1,
}

const ROWS = [
  { ...VEHICLE, id: 'v1', vehicleNumber: 'F-000001', vin: 'WVWZZZ1KZAW000001', make: 'Volkswagen', model: 'Golf', variant: 'Golf 2.0 TSI GTI DSG', plate: 'ZH 348117' },
  { ...VEHICLE, id: 'v2', vehicleNumber: 'F-000002', vin: 'TMBJR7NX0RY000002', make: 'Škoda', model: 'Octavia Combi', variant: 'Octavia Combi 2.0 TDI 4x4 Style', plate: 'BE 12345', mileage: 112300 },
  { ...VEHICLE, id: 'v3', vehicleNumber: 'F-000003', vin: 'WAUZZZF20RN000003', make: 'Audi', model: 'A4 Avant', variant: 'A4 Avant 40 TDI quattro S line', plate: null, mileage: 8900 },
]

async function serve(page: Page) {
  await serveStaffSession(page)
  // Registered after the session's: answered first. The schema is named by its list path, `…/search`.
  await page.route('**/v1/vehicle-mdm/grid-schema', (route) => route.fulfill({ json: GRID_SCHEMAS['/v1/vehicle-mdm/search'] }))
  // The «Alle» tab's count is a one-row read of the whole register; the grid's own read answers its three rows.
  await page.route('**/v1/vehicle-mdm/search?**', (route) => {
    const countRead = new URL(route.request().url()).searchParams.get('limit') === '1'
    return route.fulfill({
      json: { resolved: null, pickerCandidates: [], filtered: { items: countRead ? ROWS.slice(0, 1) : ROWS, nextCursor: null, total: countRead ? 1284 : ROWS.length, totalIsEstimate: false } },
    })
  })
}

async function shot(page: Page, name: string) {
  if (process.env.KAN1207_SHOTS) await page.screenshot({ path: `${process.env.KAN1207_SHOTS}/${name}.png` })
}

for (const width of [1440, 1600]) {
  test(`/vehicles at ${width} px: one tab «Alle» with the register's count, the search on the tabs' line`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 })
    await serve(page)
    await page.goto('/vehicles')
    await expect(page.getByRole('cell', { name: 'F-000001', exact: true })).toBeVisible()
    await expect(page.getByRole('button', { name: /^Alle, 1.?284/ })).toBeVisible()
    await expect(page.locator('[data-views-trigger-label]')).toHaveCount(0)
    const tab = (await page.locator('[data-view-tab="all"]').boundingBox())!
    const search = (await page.locator('[data-grid-toolbar] input').first().boundingBox())!
    expect(search.y).toBeLessThan(tab.y + tab.height)
    await shot(page, `kan1207-vehicles-${width}`)
  })
}

test('/vehicles: «Filter» lists the register\'s fields', async ({ page }) => {
  await page.setViewportSize({ width: 1600, height: 900 })
  await serve(page)
  await page.goto('/vehicles')
  await expect(page.getByRole('cell', { name: 'F-000001', exact: true })).toBeVisible()
  await page.getByRole('button', { name: 'Filter', exact: true }).click()
  await expect(page.getByRole('group', { name: /Filtern nach/ })).toBeVisible()
  // The panel fades in: the shot waits for it.
  await page.waitForTimeout(400)
  await shot(page, 'kan1207-vehicles-filter-1600')
})
