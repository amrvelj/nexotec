import { expect, type Page } from '@playwright/test'
import { serveStaffSession, test } from './fixtures'

// KAN-1207 (UIR-04): Nexotec › Referenzdaten on the toolbar line in a real browser — one tab «Alle» with the
// list's values, the search on the tabs' line, «Filter», «Ansicht» and refresh; the list picker stays above the
// grid and «Spalten» is gone. Shown as platform staff with the write (`reference_lists`), «Neuer Wert» included.
// `KAN1207_SHOTS=<dir>` also writes the ticket's screenshots.

const value = (valueCode: string, labelDe: string, labelFr: string, labelIt: string, labelEn: string, sortOrder: number) => ({
  id: `v-${valueCode}`, listCode: 'fuel_type', valueCode, labelDe, labelFr, labelIt, labelEn, active: true, sortOrder, version: 1,
  createdAt: '2026-01-01T09:00:00Z', updatedAt: '2026-11-02T14:30:00Z', createdBy: null, updatedBy: null,
})
const VALUES = [
  value('petrol', 'Benzin', 'Essence', 'Benzina', 'Petrol', 1),
  value('diesel', 'Diesel', 'Diesel', 'Diesel', 'Diesel', 2),
  value('electric', 'Elektrisch', 'Électrique', '', 'Electric', 3),
  value('hybrid', 'Hybrid', 'Hybride', 'Ibrido', 'Hybrid', 4),
]

async function serve(page: Page) {
  await serveStaffSession(page, { writableCapabilities: ['reference_lists'] })
  // Registered after the session's: answered first. The page reads its list through the batch endpoint.
  await page.route('**/v1/reference-data?**', (route) => {
    const codes = (new URL(route.request().url()).searchParams.get('listCodes') ?? '').split(',').filter(Boolean)
    return route.fulfill({
      json: { lists: codes.map((listCode) => ({ listCode, items: listCode === 'fuel_type' ? VALUES : [], nextCursor: null })), unknownListCodes: [] },
    })
  })
}

async function shot(page: Page, name: string) {
  if (process.env.KAN1207_SHOTS) await page.screenshot({ path: `${process.env.KAN1207_SHOTS}/${name}.png` })
}

for (const width of [1440, 1600]) {
  test(`/platform/content/reference at ${width} px: «Alle» with the list's values, the search, «Filter», «Ansicht» and refresh on the line`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 })
    await serve(page)
    await page.goto('/platform/content/reference?list=fuel_type')
    await expect(page.getByText('petrol').first()).toBeVisible()
    await expect(page.getByRole('button', { name: /^Alle, 4\b/ })).toBeVisible()
    await expect(page.locator('[data-grid-toolbar] input')).toHaveCount(1)
    await expect(page.getByRole('button', { name: 'Filter', exact: true })).toBeVisible()
    await expect(page.getByRole('button', { name: 'Ansicht', exact: true })).toBeVisible()
    await expect(page.getByRole('button', { name: 'Aktualisieren', exact: true })).toBeVisible()
    await expect(page.getByRole('button', { name: /^Spalten/ })).toHaveCount(0)
    await page.locator('[data-grid-toolbar] input').first().blur()
    await shot(page, `kan1207-reference-data-${width}`)
  })
}

test('/platform/content/reference: a link\'s status filter shows the value missing a language, «Alle» keeps counting every value', async ({ page }) => {
  await page.setViewportSize({ width: 1600, height: 900 })
  await serve(page)
  const filters = JSON.stringify([{ id: 'p', fieldId: 'status', type: 'select', condition: 'is', value: 'missing' }])
  await page.goto(`/platform/content/reference?list=fuel_type&filters=${encodeURIComponent(filters)}`)
  await expect(page.getByText('electric').first()).toBeVisible()
  await expect(page.getByText('petrol')).toHaveCount(0)
  await expect(page.getByRole('button', { name: /^Alle, 4\b/ })).toBeVisible()
  await page.locator('[data-grid-toolbar] input').first().blur()
  await shot(page, 'kan1207-reference-data-filtered-1600')
})
