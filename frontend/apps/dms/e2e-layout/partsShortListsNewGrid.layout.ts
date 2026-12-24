import { expect, type Page } from '@playwright/test'
import { serveStaffSession, test } from './fixtures'

// KAN-1207 (UIR-04): the two short parts lists — suppliers (T14) and parts without an order (T11) — on
// the toolbar line in a real browser: one tab «Alle» with its count, search, «Filter», «Ansicht» on one
// line. `KAN1207_SHOTS=<dir>` also writes the ticket's screenshots.

const SUPPLIERS = [
  ['c-1', 'Teile Muster AG', '104482', 'Bis 11:00 für die Tour 14:00'],
  ['c-2', 'Beispiel Autoteile AG', '220019', 'Bis 16:00 für den nächsten Morgen'],
  ['c-3', 'Reifen Center Mittelland', '88310', 'Bis 12:00'],
].map(([contactId, name, accountNumber, orderCutoff]) => ({
  contactId, name, isSupplier: true, accountNumber, orderCutoff, shopUrl: null, orderEmail: null, deliveryTimes: null,
  returnDays: 30, oldPartsReturnDays: null, version: 1,
}))

const PARTS = [
  ['row-1', 'ZK-BKR6E', 'Zündkerze BKR6E', 'Teile Muster AG', 'TB-2026-00007', '2.000'],
  ['row-2', 'OL-5W30-LL', 'Motoröl 5W-30 Longlife', 'Beispiel Autoteile AG', 'TB-2026-00011', '5.000'],
  ['row-3', 'FI-AIR-1180', 'Luftfilter', 'Teile Muster AG', 'TB-2026-00012', '1.000'],
].map(([id, articleNumber, articleName, supplierName, purchaseOrderNumber, quantity]) => ({
  id, cause: 'surplus', articleId: `a-${id}`, articleNumber, articleName, unit: 'Stk', locationId: 'location-1',
  locationName: 'Hauptsitz Zürich', purchaseOrderId: `po-${id}`, purchaseOrderNumber, supplierContactId: 'c-1', supplierName,
  cameWithOrderNumber: null, quantity, since: '2026-12-12T09:30:00Z', cost: { unitValue: '12.5000', value: '25.0000000' },
}))

async function serve(page: Page) {
  await serveStaffSession(page)
  await page.route('**/v1/dealerships/*/parts/suppliers?**', (route) =>
    route.fulfill({ json: { items: SUPPLIERS, nextCursor: null, total: SUPPLIERS.length, totalIsEstimate: false } }),
  )
  await page.route('**/v1/dealerships/*/parts/suppliers', (route) =>
    route.fulfill({ json: { items: SUPPLIERS, nextCursor: null, total: SUPPLIERS.length, totalIsEstimate: false } }),
  )
  await page.route('**/v1/dealerships/*/parts/without-order', (route) => route.fulfill({ json: { items: PARTS, writeOffReasonsListed: false } }))
}

async function shot(page: Page, name: string) {
  if (process.env.KAN1207_SHOTS) await page.screenshot({ path: `${process.env.KAN1207_SHOTS}/${name}.png` })
}

for (const [path, firstRow, count, name] of [
  ['/parts/suppliers', 'Teile Muster AG', 3, 'kan1207-parts-suppliers-1600'],
  ['/parts/without-order', 'ZK-BKR6E', 3, 'kan1207-parts-without-order-1600'],
] as const) {
  test(`${path}: one tab «Alle» with its count, beside the search`, async ({ page }) => {
    await page.setViewportSize({ width: 1600, height: 900 })
    await serve(page)
    await page.goto(path)
    await expect(page.getByText(firstRow).first()).toBeVisible()
    await expect(page.getByRole('button', { name: new RegExp(`^Alle, ${count}`) })).toBeVisible()
    const tab = (await page.locator('[data-view-tab="all"]').boundingBox())!
    const search = (await page.locator('[data-grid-toolbar] input').first().boundingBox())!
    expect(search.y).toBeLessThan(tab.y + tab.height)
    await shot(page, name)
  })
}
