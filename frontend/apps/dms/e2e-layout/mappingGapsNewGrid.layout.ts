import { expect, type Page } from '@playwright/test'
import { serveStaffSession, test } from './fixtures'

// KAN-1207 (UIR-04): Katalog › Zuordnungslücken on the toolbar line in a real browser — «Alle», the search on the
// line, «Filter», «Ansicht» and refresh; the old action bar is gone; «Zuordnen» on every row. Platform staff see the
// tab. `KAN1207_SHOTS=<dir>` also writes the ticket's screenshots.

const gap = (id: string, codeGroup: string, providerCode: string, occurrences: number, lastSeenAt: string) => ({
  id, provider: 'auto_i_dat', vehicleKind: 'car', codeGroup, providerCode, occurrences,
  firstSeenAt: '2026-01-02T12:00:00Z', lastSeenAt, resolved: false, resolvedAt: null, resolvedValueCode: null,
})
const GAPS = [
  gap('g-1', 'fuel_type', '17', 1250, '2026-12-20T09:00:00Z'),
  gap('g-2', 'colour_area', 'MET', 340, '2026-12-18T09:00:00Z'),
  gap('g-3', 'euronorm', 'E6D', 88, '2026-12-01T09:00:00Z'),
  gap('g-4', 'drive', 'AWD', 12, '2026-11-14T09:00:00Z'),
  gap('g-5', 'vehicle_class', 'K2', 3, '2026-10-02T09:00:00Z'),
]

async function serve(page: Page) {
  await serveStaffSession(page)
  // Registered after the session's: answered first.
  await page.route('**/v1/vehicle-mdm/mapping-gaps?**', (route) => route.fulfill({ json: { items: GAPS, nextCursor: null } }))
}

async function shot(page: Page, name: string) {
  await page.locator('[data-grid-toolbar] input').first().blur()
  if (process.env.KAN1207_SHOTS) await page.screenshot({ path: `${process.env.KAN1207_SHOTS}/${name}.png` })
}

for (const width of [1440, 1600]) {
  test(`/catalogue?tab=mapping-gaps at ${width} px: «Alle», the search, «Filter», «Ansicht» and refresh on the line`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 })
    await serve(page)
    await page.goto('/catalogue?tab=mapping-gaps')
    await expect(page.getByText('fuel_type').first()).toBeVisible()
    await expect(page.getByRole('button', { name: /^Alle, 5\b/ })).toBeVisible()
    await expect(page.locator('[data-grid-toolbar] input')).toHaveCount(1)
    await expect(page.getByRole('button', { name: 'Filter', exact: true })).toBeVisible()
    await expect(page.getByRole('button', { name: 'Ansicht', exact: true })).toBeVisible()
    await expect(page.getByRole('button', { name: 'Zuordnen' })).toHaveCount(5)
    await shot(page, `kan1207-mapping-gaps-${width}`)
  })
}

test('/catalogue?tab=mapping-gaps: a link\'s «Vorkommen» filter and sort, «Alle» keeps counting', async ({ page }) => {
  await page.setViewportSize({ width: 1600, height: 900 })
  await serve(page)
  const filters = JSON.stringify([{ id: 'p', fieldId: 'occurrences', type: 'number', condition: 'atLeast', value: 50 }])
  await page.goto(`/catalogue?tab=mapping-gaps&gapsSort=occurrences:desc&gapsFilters=${encodeURIComponent(filters)}`)
  await expect(page.getByText('fuel_type').first()).toBeVisible()
  await expect(page.getByText('vehicle_class')).toHaveCount(0)
  await expect(page.getByRole('button', { name: /^Alle, 5\b/ })).toBeVisible()
  await shot(page, 'kan1207-mapping-gaps-filtered-1600')
})

// The search placeholder is whole on the line in every UI language at 1440 px (§ i18n: no ellipsis on a label).
for (const language of ['de', 'fr', 'it', 'en'] as const) {
  test(`/catalogue?tab=mapping-gaps: the search placeholder is whole in ${language} at 1440 px`, async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 })
    await serve(page)
    // Registered after the session's: answers first.
    await page.route('**/v1/me/preferences/ui', (route) => route.fulfill({ json: { payload: { uiLanguage: language } } }))
    await page.goto('/catalogue?tab=mapping-gaps')
    await expect(page.locator('html')).toHaveAttribute('lang', new RegExp(`^${language}`))
    await expect(page.getByText('fuel_type').first()).toBeVisible()
    const input = page.locator('[data-grid-toolbar] input').first()
    const fits = await input.evaluate((el: HTMLInputElement) => {
      const style = getComputedStyle(el)
      const canvas = document.createElement('canvas').getContext('2d')!
      canvas.font = `${style.fontWeight} ${style.fontSize} ${style.fontFamily}`
      const room = el.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight)
      return { text: el.placeholder, width: canvas.measureText(el.placeholder).width, room }
    })
    expect(fits.width, `«${fits.text}»`).toBeLessThanOrEqual(fits.room)
  })
}
