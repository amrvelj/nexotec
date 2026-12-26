import { expect, type Page } from '@playwright/test'
import { summary } from '../src/modules/parts/test/articleFixtures'
import { serveStaffSession, test } from './fixtures'

// KAN-1207 (UIR-04): a supplier's «Artikel» tab (T15) on the toolbar line in a real browser — «Alle» with his
// articles, the search, «Filter», «Ansicht» and refresh, the filter sign on the headings; the old action bar and
// «Spalten» are gone. `KAN1207_SHOTS=<dir>` also writes the ticket's screenshots.

const SUPPLIER = {
  contactId: 'contact-9', name: 'Teile Muster AG', isSupplier: true, accountNumber: '104482',
  shopUrl: 'https://shop.teile-muster.example', orderEmail: 'bestellung@teile-muster.example',
  deliveryTimes: 'Tour 14:00 und Tour 07:30', orderCutoff: 'Bis 11:00 für die Tour 14:00', returnDays: 14,
  oldPartsReturnDays: 30, version: 2,
}
const ROWS = [
  summary(),
  summary({ id: 'a-2', number: 'BR-PAD-0451', name: 'Bremsbeläge vorne', articleGroupName: 'Bremsen', unitName: 'Satz' }),
  summary({ id: 'a-3', number: 'FI-AIR-1180', name: 'Luftfilter', articleGroupName: 'Filter', unitName: 'Stk', kind: 'without_stock' }),
]

async function serve(page: Page) {
  await serveStaffSession(page)
  // Registered after the session's: answered first.
  await page.route('**/v1/dealerships/*/parts/suppliers/contact-9', (route) => route.fulfill({ json: SUPPLIER }))
  await page.route('**/v1/dealerships/*/parts/articles?**', (route) => {
    const q = new URL(route.request().url()).searchParams.get('q')?.toLowerCase()
    const items = ROWS.filter((r) => !q || r.name.toLowerCase().includes(q))
    return route.fulfill({ json: { items, nextCursor: null, total: items.length, totalIsEstimate: false } })
  })
}

async function shot(page: Page, name: string) {
  if (process.env.KAN1207_SHOTS) await page.screenshot({ path: `${process.env.KAN1207_SHOTS}/${name}.png` })
}

for (const width of [1440, 1600]) {
  test(`/parts/suppliers/contact-9?tab=articles at ${width} px: the tab on the toolbar line`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 })
    await serve(page)
    await page.goto('/parts/suppliers/contact-9?tab=articles')
    await expect(page.getByText('Bremsbeläge vorne')).toBeVisible()
    const toolbar = page.locator('[data-grid-toolbar]')
    await expect(toolbar.getByRole('button', { name: /^Alle, 3\b/ })).toBeVisible()
    await expect(toolbar.getByPlaceholder(/./)).toBeVisible()
    await expect(toolbar.getByRole('button', { name: 'Filter', exact: true })).toBeVisible()
    await expect(toolbar.getByRole('button', { name: 'Ansicht', exact: true })).toBeVisible()
    await expect(page.getByRole('button', { name: /^Spalten/ })).toHaveCount(0)
    await expect(page.getByRole('button', { name: /^Filtern, sortieren, ausblenden: / }).first()).toBeAttached()
    await shot(page, `kan1207-supplier-articles-${width}`)
  })
}

test('/parts/suppliers/contact-9?tab=articles: a search narrows the rows, «Alle» keeps counting his articles', async ({ page }) => {
  await page.setViewportSize({ width: 1600, height: 900 })
  await serve(page)
  await page.goto('/parts/suppliers/contact-9?tab=articles')
  await expect(page.getByText('Bremsbeläge vorne')).toBeVisible()
  await page.locator('[data-grid-toolbar]').getByPlaceholder(/./).fill('brems')
  await expect(page.getByText('Luftfilter')).toHaveCount(0)
  await expect(page.locator('[data-grid-toolbar]').getByRole('button', { name: /^Alle, 3\b/ })).toBeVisible()
  await shot(page, 'kan1207-supplier-articles-search-1600')
})
