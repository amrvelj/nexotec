import { expect, type Page } from '@playwright/test'
import { serveStaffSession, test } from './fixtures'

// KAN-1207 (UIR-04): the car page's Wagenbuch on the toolbar line in a real browser — «Alle» with the entries'
// count, «Filter», «Ansicht» and refresh, every heading's filter sign, no search box; the result above unchanged.
// `KAN1207_SHOTS=<dir>` also writes the ticket's screenshots.

const NOW = '2026-12-22T09:00:00Z'
const ITEM = {
  id: 's1', stockNumber: 'S-000006', vehicleLabel: 'VW Golf VIII 1.5 eTSI Style DSG', vin: 'WVWZZZCDZMW123451', vehicleId: null,
  condition: 'used', conditionChangeTargets: [], lifecycleStatus: 'in_stock', reservationState: 'none', ageingBucket: 'green',
  daysInStock: 12, odometerKm: 42300, listPrice: '42700.00', effectivePrice: '27900.00', basePrice: null, bodyStyle: 'Limousine',
  exteriorColour: 'Delfingrau Metallic', firstRegistrationDate: '2021-03-15', inStockAt: NOW, leftStockAt: null, isInvoiceable: true,
  locationId: null, locationLabel: 'Bern', notionalInputTaxAmount: null, notionalInputTaxApplicable: false,
  notionalInputTaxOverridden: false, notionalInputTaxRate: null, orderDate: null, expectedDelivery: null, pipelineRef: null,
  purchaseDate: '2026-12-01', purchaseInvoiceRef: null, purchasePrice: '21500.00', supplierIsVatRegistered: true,
  supplierContactId: null, supplierLabel: 'Test Lieferant AG', valuationRefAmount: null, valuationRefId: null,
  valuationRefSource: null, valuationRefValuedAt: null, plate: 'ZH 120521', createdAt: NOW, updatedAt: NOW, version: 1,
  costBasis: '21500.00', margin: '4309.07', marginPercent: '16.7',
}
const entry = (id: string, category: string, direction: string, amount: string, occurredAt: string, isAuto = false) => ({
  id, stockItemId: 's1', category, direction, amount, occurredAt, sourceRef: '', isAuto, createdAt: occurredAt,
})
const ENTRIES = [
  entry('l-1', 'einstandspreis', 'cost', '21500.00', '2026-12-01T09:00:00Z', true),
  entry('l-2', 'aufbereitung', 'cost', '480.00', '2026-12-05T09:00:00Z'),
  entry('l-3', 'reparatur', 'cost', '1250.00', '2026-12-09T09:00:00Z'),
  entry('l-4', 'zusatzerloes', 'revenue', '300.00', '2026-12-15T09:00:00Z'),
]

async function serve(page: Page) {
  await serveStaffSession(page)
  // Registered after the session's: answered first.
  await page.route('**/v1/inventory/stock-items/s1', (route) => route.fulfill({ json: ITEM }))
  await page.route('**/v1/inventory/stock-items/s1/ledger-entries**', (route) => route.fulfill({ json: { items: ENTRIES } }))
}

async function shot(page: Page, name: string) {
  if (process.env.KAN1207_SHOTS) await page.screenshot({ path: `${process.env.KAN1207_SHOTS}/${name}.png` })
}

const grid = (page: Page) => page.getByRole('table', { name: 'Wagenbuch' })

for (const width of [1440, 1600]) {
  test(`/stock/s1?tab=wagenbuch at ${width} px: the Wagenbuch on the toolbar line, every heading filters`, async ({ page }) => {
    await page.setViewportSize({ width, height: 1000 })
    await serve(page)
    await page.goto('/stock/s1?tab=wagenbuch')
    await expect(grid(page).getByText('Aufbereitung')).toBeVisible()
    const toolbar = page.locator('[data-grid-toolbar]')
    await expect(toolbar.getByRole('button', { name: /^Alle, 4\b/ })).toBeVisible()
    await expect(toolbar.locator('input')).toHaveCount(0)
    await expect(toolbar.getByRole('button', { name: 'Filter', exact: true })).toBeVisible()
    for (const column of ['Datum', 'Kategorie', 'Betrag', 'Herkunft']) {
      await expect(grid(page).getByRole('button', { name: `Filtern, sortieren, ausblenden: ${column}`, exact: true })).toBeAttached()
    }
    await shot(page, `kan1207-wagenbuch-${width}`)
  })
}

test('/stock/s1?tab=wagenbuch: a link\'s «Herkunft ist Manuell» narrows the rows, «Alle» keeps counting', async ({ page }) => {
  await page.setViewportSize({ width: 1600, height: 1000 })
  await serve(page)
  const filters = JSON.stringify([{ id: 'p', fieldId: 'source', type: 'select', condition: 'is', value: 'manual' }])
  await page.goto(`/stock/s1?tab=wagenbuch&wagenbuchFilters=${encodeURIComponent(filters)}`)
  await expect(grid(page).getByText('Reparatur')).toBeVisible()
  await expect(grid(page).getByText('Einstandspreis')).toHaveCount(0)
  await expect(page.locator('[data-grid-toolbar]').getByRole('button', { name: /^Alle, 4\b/ })).toBeVisible()
  await shot(page, 'kan1207-wagenbuch-filtered-1600')
})
