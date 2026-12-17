import { readFileSync } from 'node:fs'

import { expect, type Page } from '@playwright/test'
import { serveStaffSession, test } from './fixtures'

// KAN-1178 (E2E 2026-12-15, KAN-956 F1): on the Vehicles list at 1440 px a
// VIN showed about 13 of its 17 characters, and plain cells were cut
// mid-character with no «…»; the grid scrolled sideways, but no scrollbar
// showed, so the right-hand columns were out of view unannounced. In a real
// browser, here: every plain cell that does not fit ends in «…» drawn by the
// box that holds its text, a VIN is whole, and the scroll area keeps a
// horizontal scrollbar that takes up room (not an overlay that hides).

const GRID_SCHEMAS = JSON.parse(readFileSync(new URL('../src/api/gridSchemas.json', import.meta.url), 'utf8')) as Record<
  string,
  unknown
>

const VEHICLE = {
  catalogueMatchStatus: 'matched',
  catalogueVariantId: null,
  createdAt: '2026-01-01T00:00:00Z',
  firstRegistrationDate: '2021-03-01',
  identifierKind: 'vin',
  mergedIntoVehicleId: null,
  mileage: 48500,
  stammnummer: '123.456.789',
  typeApprovalNumber: '1KB123',
  updatedAt: '2026-01-01T00:00:00Z',
  vehicleStatus: 'active',
  version: 1,
}

const ROWS = [
  { ...VEHICLE, id: 'v1', vehicleNumber: 'F-000001', vin: 'WVWZZZ1KZAW000001', make: 'Volkswagen', model: 'Caddy Maxi Kombi', variant: 'Caddy Maxi Kombi 2.0 TDI 4MOTION Comfortline DSG', plate: 'ZH 348117' },
  { ...VEHICLE, id: 'v2', vehicleNumber: 'F-000002', vin: 'TMBJR7NX0RY000002', make: 'Škoda', model: 'Enyaq Coupé', variant: 'Enyaq Coupé iV 80x Sportline 4x4 Laurin & Klement', plate: 'BE 12345' },
]

// Headless Chromium hides scrollbars (`--hide-scrollbars`) and on Linux draws classic ones.
// The finding was an overlay scrollbar (it takes no room and shows only while scrolling, as on
// macOS): Chromium's own overlay mode stands in for the Mac's, for every test of this file.
test.use({ launchOptions: { ignoreDefaultArgs: ['--hide-scrollbars'], args: ['--enable-features=OverlayScrollbar'] } })

async function openVehicles(page: Page) {
  await serveStaffSession(page)
  // Registered after the session's: answered first. The Vehicles grid reads its schema at
  // `/vehicle-mdm/grid-schema`; the generated schemas name it by its list path, `…/search`.
  await page.route('**/v1/vehicle-mdm/grid-schema', (route) => route.fulfill({ json: GRID_SCHEMAS['/v1/vehicle-mdm/search'] }))
  await page.route('**/v1/vehicle-mdm/search?**', (route) =>
    route.fulfill({
      json: { resolved: null, pickerCandidates: [], filtered: { items: ROWS, nextCursor: null, total: ROWS.length, totalIsEstimate: false } },
    }),
  )
  await page.goto('/vehicles')
  await expect(page.getByRole('cell', { name: 'F-000002', exact: true })).toBeVisible()
}

test('a VIN is whole at 1440 px', async ({ page }) => {
  await openVehicles(page)
  const vin = page.locator('[data-dg-cell-text]', { hasText: 'WVWZZZ1KZAW000001' })
  const fits = await vin.evaluate((el) => el.scrollWidth <= el.clientWidth)
  expect(fits).toBe(true)
})

test('a plain cell that does not fit ends in «…», drawn by the box that holds its text', async ({ page }) => {
  await openVehicles(page)
  const cut = await page.locator('[data-dg-cell-text]').evaluateAll((boxes) =>
    boxes
      .filter((el) => el.scrollWidth > el.clientWidth)
      .map((el) => {
        const style = getComputedStyle(el)
        return { text: el.textContent, ellipsis: style.textOverflow === 'ellipsis' && style.overflowX === 'hidden' && style.whiteSpace === 'nowrap' }
      }),
  )
  // The long variants are cut at 1440 px: the test sees the case it is named after.
  expect(cut.length).toBeGreaterThan(0)
  expect(cut.filter((box) => !box.ellipsis)).toEqual([])
})

test('the full text of a cut cell is named on hover, on the row link the pointer is on', async ({ page }) => {
  await openVehicles(page)
  const box = page.locator('[data-dg-cell-text]', { hasText: 'Enyaq Coupé iV 80x' })
  const cut = await box.evaluate((el) => el.scrollWidth > el.clientWidth)
  expect(cut).toBe(true)
  // The row's link lies over the unpinned cells: the pointer is on the link, as a person's is.
  const rect = await box.boundingBox()
  if (!rect) throw new Error('the cut cell has no box')
  await page.mouse.move(rect.x + rect.width / 2, rect.y + rect.height / 2)
  const row = page.getByRole('row').filter({ has: box })
  await expect(row.locator('a.dg-row-link')).toHaveAttribute('title', 'Enyaq Coupé iV 80x Sportline 4x4 Laurin & Klement')
})

test('a grid wider than its region shows a horizontal scrollbar that takes room', async ({ page }) => {
  await openVehicles(page)
  const scroll = page.locator('.dg-scroll')
  const measured = await scroll.evaluate((el: HTMLElement) => ({
    overflows: el.scrollWidth > el.clientWidth,
    // A classic scrollbar takes its height from the box's client area; an overlay one takes none.
    scrollbar: el.offsetHeight - el.clientHeight - parseFloat(getComputedStyle(el).borderTopWidth) - parseFloat(getComputedStyle(el).borderBottomWidth),
  }))
  expect(measured.overflows).toBe(true)
  expect(measured.scrollbar).toBeGreaterThan(0)
})
