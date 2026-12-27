import { expect, type Page } from '@playwright/test'
import { serveStaffSession, test } from './fixtures'

// KAN-1207 (UIR-04): Nexotec › Übersetzungen › UI-Texte, the missing-key log below the keys, on its own toolbar line in
// a real browser — «Alle» with the reports, «Filter», «Ansicht» and refresh, no search box; «Spalten» is gone.
// `KAN1207_SHOTS=<dir>` also writes the ticket's screenshots.

const REPORTS = [
  { key: 'stock.list.margin.hint', language: 'fr', reportCount: 3, firstReportedAt: '2026-11-30T08:00:00Z', lastReportedAt: '2026-12-01T09:00:00Z' },
  { key: 'contact.merge.title', language: 'it', reportCount: 1234, firstReportedAt: '2026-11-29T08:00:00Z', lastReportedAt: '2026-12-02T09:00:00Z' },
  { key: 'parts.order.sent', language: 'en', reportCount: 12, firstReportedAt: '2026-11-28T08:00:00Z', lastReportedAt: '2026-11-30T09:00:00Z' },
  { key: 'sales.offer.validity', language: 'fr', reportCount: 1, firstReportedAt: '2026-11-27T08:00:00Z', lastReportedAt: '2026-11-27T09:00:00Z' },
]

async function serve(page: Page) {
  await serveStaffSession(page, { writableCapabilities: ['ui_translations'] })
  // Registered after the session's: answered first.
  await page.route('**/v1/platform/ui-translations?**', (route) => route.fulfill({ json: { items: [], nextCursor: null, total: 0, totalIsEstimate: false } }))
  await page.route('**/v1/platform/ui-translations/namespaces', (route) => route.fulfill({ json: { items: [] } }))
  await page.route('**/v1/platform/ui-translations/missing**', (route) => route.fulfill({ json: { items: REPORTS } }))
}

async function shot(page: Page, name: string) {
  await page.getByRole('heading', { name: 'Gemeldete fehlende Schlüssel' }).scrollIntoViewIfNeeded()
  if (process.env.KAN1207_SHOTS) await page.screenshot({ path: `${process.env.KAN1207_SHOTS}/${name}.png` })
}
const logLine = (page: Page) => page.locator('[data-grid-toolbar]').nth(1)

for (const width of [1440, 1600]) {
  test(`/platform/content/translations at ${width} px: the missing-key log's line has «Alle», «Filter», «Ansicht» and refresh`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 })
    await serve(page)
    await page.goto('/platform/content/translations')
    await expect(page.getByText('contact.merge.title').first()).toBeVisible()
    await expect(logLine(page).getByRole('button', { name: /^Alle, 4\b/ })).toBeVisible()
    await expect(logLine(page).locator('input')).toHaveCount(0)
    await expect(logLine(page).getByRole('button', { name: 'Filter', exact: true })).toBeVisible()
    await expect(logLine(page).getByRole('button', { name: 'Ansicht', exact: true })).toBeVisible()
    await expect(page.getByRole('button', { name: /^Spalten/ })).toHaveCount(0)
    await shot(page, `kan1207-missing-keys-${width}`)
  })
}

test('/platform/content/translations: a link\'s language filter on the log shows the French reports, «Alle» keeps counting', async ({ page }) => {
  await page.setViewportSize({ width: 1600, height: 900 })
  await serve(page)
  const filters = JSON.stringify([{ id: 'p', fieldId: 'language', type: 'select', condition: 'is', value: 'fr' }])
  await page.goto(`/platform/content/translations?missingFilters=${encodeURIComponent(filters)}`)
  await expect(page.getByText('stock.list.margin.hint').first()).toBeVisible()
  await expect(page.getByText('contact.merge.title')).toHaveCount(0)
  await expect(logLine(page).getByRole('button', { name: /^Alle, 4\b/ })).toBeVisible()
  await shot(page, 'kan1207-missing-keys-filtered-1600')
})
