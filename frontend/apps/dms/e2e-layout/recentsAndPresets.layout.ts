import { readFileSync } from 'node:fs'

import { expect, type Page } from '@playwright/test'
import { serveStaffSession, test } from './fixtures'

// KAN-946 in a real browser: the global search opens on the records opened last (FR-UI-08), and «Ansicht» offers
// «Alle», «Keine» and «Standard» above the columns (FR-UI-02). `KAN946_SHOTS=<dir>` also writes the screenshots.

const GRID_SCHEMAS = JSON.parse(readFileSync(new URL('../src/api/gridSchemas.json', import.meta.url), 'utf8')) as Record<
  string,
  unknown
>

const id = (n: number) => `0199b0a0-0000-7000-8000-${String(n).padStart(12, '0')}`
const vehicle = (n: number, vin: string, make: string, model: string, plate: string) => ({
  id: id(n), vehicleNumber: `F-00000${n}`, vin, make, model, variant: null, plate, currentPlate: plate, mileage: 48500, stammnummer: null,
  typeApprovalNumber: null, firstRegistrationDate: '2021-03-01', vehicleStatus: 'active', catalogueMatchStatus: 'matched',
  catalogueVariantId: null, mergedIntoVehicleId: null, stockItem: null, identifierKind: 'vin', version: 1,
  createdAt: '2026-01-01T00:00:00Z', updatedAt: '2026-01-01T00:00:00Z',
})
const VEHICLES = [
  vehicle(1, 'WVWZZZ1KZAW000001', 'Volkswagen', 'Golf', 'ZH 348117'),
  vehicle(2, 'TMBJR7NX0RY000002', 'Škoda', 'Octavia Combi', 'BE 12345'),
]
const CONTACT = {
  id: id(9), contactNumber: 'K-000123', contactType: 'person', firstName: 'Anna', lastName: 'Meier', lifecycleStatus: 'active',
  address: { addressPostalCode: '3011', addressLocality: 'Bern' },
}
const opened = (n: number, minute: number) => ({ id: id(n), dealershipId: 'dealership-1', openedAt: `2026-12-26T10:${minute}:00.000Z` })

async function serve(page: Page) {
  await serveStaffSession(page)
  // Registered after the session's: answered first.
  await page.route('**/v1/me/preferences', (route) =>
    route.fulfill({
      json: {
        items: [
          { scope: 'recent:vehicle', payload: { schemaVersion: 1, items: [opened(1, 30), opened(2, 10)] }, updatedAt: null },
          { scope: 'recent:contact', payload: { schemaVersion: 1, items: [opened(9, 20)] }, updatedAt: null },
        ],
      },
    }),
  )
  await page.route(`**/v1/contacts/${id(9)}`, (route) => route.fulfill({ json: CONTACT }))
  for (const car of VEHICLES) await page.route(`**/v1/vehicle-mdm/${car.id}`, (route) => route.fulfill({ json: car }))
  await page.route('**/v1/vehicle-mdm/grid-schema', (route) => route.fulfill({ json: GRID_SCHEMAS['/v1/vehicle-mdm/search'] }))
  await page.route('**/v1/vehicle-mdm/search?**', (route) =>
    route.fulfill({
      json: { resolved: null, pickerCandidates: [], filtered: { items: VEHICLES, nextCursor: null, total: VEHICLES.length, totalIsEstimate: false } },
    }),
  )
}

async function shot(page: Page, name: string) {
  // The dialog and the menu fade in: the shot waits for them.
  await page.waitForTimeout(400)
  if (process.env.KAN946_SHOTS) await page.screenshot({ path: `${process.env.KAN946_SHOTS}/${name}.png` })
}

test('⌘K with nothing typed: the records opened last, newest first', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  await serve(page)
  await page.goto('/vehicles')
  await expect(page.getByText('F-000001', { exact: true })).toBeVisible()
  await page.keyboard.press('Control+k')
  const rows = page.getByRole('dialog').getByRole('option')
  await expect(rows).toHaveText([/Volkswagen/, /Anna Meier/, /Octavia Combi/])
  await shot(page, 'kan946-search-recents')
  await page.keyboard.press('ArrowDown')
  await expect(rows.nth(1)).toHaveAttribute('aria-selected', 'true')
})

test('«Ansicht»: «Keine» leaves the locked column, «Standard» brings the default ones back', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  await serve(page)
  await page.goto('/vehicles')
  await expect(page.getByText('F-000001', { exact: true })).toBeVisible()
  // By its text: the tick boxes' column has a name («Alle auswählen») and no heading.
  const headings = page.getByRole('columnheader').filter({ hasText: /\S/ })
  const before = await headings.allTextContents()
  expect(before.length).toBeGreaterThan(5)
  await page.getByRole('button', { name: 'Ansicht', exact: true }).click()
  const presets = page.getByRole('group', { name: 'Vorlagen' })
  await expect(presets.getByRole('button')).toHaveText(['Alle', 'Keine', 'Standard'])
  await shot(page, 'kan946-column-presets')
  await presets.getByRole('button', { name: 'Keine' }).click()
  await expect(headings).toHaveText(['Fahrzeugnr.'])
  await presets.getByRole('button', { name: 'Standard' }).click()
  await expect(headings).toHaveText(before)
})
