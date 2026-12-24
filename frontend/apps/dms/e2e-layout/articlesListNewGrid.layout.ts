import { expect, type Page } from '@playwright/test'
import { summary } from '../src/modules/parts/test/articleFixtures'
import { serveStaffSession, test } from './fixtures'

// KAN-1207 (UIR-04): the articles list (T2) on the toolbar line in a real browser — «Alle» and the four
// chips as one line of tabs with the server's counts. `KAN1207_SHOTS=<dir>` also writes the ticket's
// screenshots (exit criterion: a screenshot of each list).

const ROWS = [
  summary(),
  summary({ id: 'a-2', number: 'BR-PAD-0451', name: 'Bremsbeläge vorne', articleGroupName: 'Bremsen', unitName: 'Satz', isUnchecked: true }),
  summary({ id: 'a-3', number: 'FI-AIR-1180', name: 'Luftfilter', articleGroupName: 'Filter', unitName: 'Stk', isListPriceOld: true, kind: 'without_stock' }),
  summary({ id: 'a-4', number: 'WI-BLD-0650', name: 'Wischerblatt 650 mm', articleGroupName: 'Zubehör', unitName: 'Stk', isActive: false }),
]

async function serveArticles(page: Page) {
  await serveStaffSession(page)
  await page.route('**/v1/dealerships/*/parts/articles/chip-counts', (route) =>
    route.fulfill({
      json: {
        all: { count: 4, isEstimate: false },
        withoutStock: { count: 1, isEstimate: false },
        unchecked: { count: 1, isEstimate: false },
        listPriceOld: { count: 1, isEstimate: false },
        inactive: { count: 1, isEstimate: false },
      },
    }),
  )
  await page.route('**/v1/dealerships/*/parts/articles?**', (route) => {
    const chip = new URL(route.request().url()).searchParams.get('chip')
    const items = ROWS.filter(
      (r) =>
        !chip ||
        (chip === 'unchecked' && r.isUnchecked) ||
        (chip === 'list_price_old' && r.isListPriceOld) ||
        (chip === 'inactive' && !r.isActive) ||
        (chip === 'without_stock' && r.number === 'FI-AIR-1180'),
    )
    return route.fulfill({ json: { items, nextCursor: null, total: items.length, totalIsEstimate: false } })
  })
}

async function shot(page: Page, name: string) {
  if (process.env.KAN1207_SHOTS) await page.screenshot({ path: `${process.env.KAN1207_SHOTS}/${name}.png` })
}

test('«Alle» and the four chips are one line of tabs with counts, beside the search', async ({ page }) => {
  await page.setViewportSize({ width: 1600, height: 900 })
  await serveArticles(page)
  await page.goto('/parts/articles')
  await expect(page.getByText('OL-5W30-LL')).toBeVisible()
  for (const id of ['all', 'without_stock', 'unchecked', 'list_price_old', 'inactive']) {
    await expect(page.locator(`[data-view-tab="${id}"]`)).toBeVisible()
  }
  const tab = (await page.locator('[data-view-tab="all"]').boundingBox())!
  const search = (await page.getByPlaceholder(/./).first().boundingBox())!
  expect(search.y).toBeLessThan(tab.y + tab.height)
  await shot(page, 'kan1207-articles-list-1600')
})

test('a tab and a heading filter (screenshot)', async ({ page }) => {
  await page.setViewportSize({ width: 1600, height: 900 })
  await serveArticles(page)
  await page.goto('/parts/articles')
  await expect(page.getByText('OL-5W30-LL')).toBeVisible()
  await page.locator('[data-view-tab="unchecked"]').click()
  await expect(page.getByRole('row').filter({ hasText: 'OL-5W30-LL' })).toHaveCount(0)
  await page.getByRole('button', { name: /^Filtern, sortieren, ausblenden: / }).nth(1).click()
  await expect(page.getByRole('dialog')).toBeVisible()
  await page.waitForTimeout(300)
  await shot(page, 'kan1207-articles-list-filter-1600')
})
