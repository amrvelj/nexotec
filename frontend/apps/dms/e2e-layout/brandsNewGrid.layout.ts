import { expect, type Page } from '@playwright/test'
import { serveStaffSession, test } from './fixtures'

// KAN-1207 (UIR-04): Katalog › Marken on the toolbar line in a real browser — «Alle» with every brand, the search on
// the line, «Filter», «Ansicht» and refresh; «Marke erfassen» above the grid; the old action bar is gone. Platform staff
// see the tab. `KAN1207_SHOTS=<dir>` also writes the ticket's screenshots.

const brand = (id: string, code: string, displayName: string, updatedAt: string) =>
  ({ id, code, displayName, version: 1, createdAt: '2026-01-05T08:00:00Z', updatedAt })
const BRANDS = [
  brand('b-vw', 'vw', 'Volkswagen', '2026-11-02T08:00:00Z'),
  brand('b-audi', 'audi', 'Audi', '2026-10-01T08:00:00Z'),
  brand('b-skoda', 'skoda', 'Škoda', '2026-12-01T08:00:00Z'),
  brand('b-seat', 'seat', 'Seat', '2026-09-15T08:00:00Z'),
  brand('b-cupra', 'cupra', 'Cupra', '2026-12-10T08:00:00Z'),
]

async function serve(page: Page) {
  await serveStaffSession(page)
  // Registered after the session's: answered first.
  await page.route('**/v1/vehicle-mdm/brands?**', (route) => route.fulfill({ json: { items: BRANDS, nextCursor: null } }))
}

async function shot(page: Page, name: string) {
  await page.locator('[data-grid-toolbar] input').first().blur()
  if (process.env.KAN1207_SHOTS) await page.screenshot({ path: `${process.env.KAN1207_SHOTS}/${name}.png` })
}

for (const width of [1440, 1600]) {
  test(`/catalogue?tab=brands at ${width} px: «Alle», the search, «Filter», «Ansicht» and refresh on the line`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 })
    await serve(page)
    await page.goto('/catalogue?tab=brands')
    await expect(page.getByText('Volkswagen').first()).toBeVisible()
    await expect(page.getByRole('button', { name: /^Alle, 5\b/ })).toBeVisible()
    await expect(page.locator('[data-grid-toolbar] input')).toHaveCount(1)
    await expect(page.getByRole('button', { name: 'Filter', exact: true })).toBeVisible()
    await expect(page.getByRole('button', { name: 'Ansicht', exact: true })).toBeVisible()
    await expect(page.getByRole('button', { name: 'Marke erfassen' })).toBeVisible()
    await shot(page, `kan1207-brands-${width}`)
  })
}

test('/catalogue?tab=brands: a link\'s «Geändert» filter and sort, «Alle» keeps counting', async ({ page }) => {
  await page.setViewportSize({ width: 1600, height: 900 })
  await serve(page)
  const filters = JSON.stringify([{ id: 'p', fieldId: 'updatedAt', type: 'date', condition: 'onOrAfter', value: '2026-11-01' }])
  await page.goto(`/catalogue?tab=brands&brandsSort=displayName:asc&brandsFilters=${encodeURIComponent(filters)}`)
  await expect(page.getByText('Volkswagen').first()).toBeVisible()
  await expect(page.getByText('Audi')).toHaveCount(0)
  await expect(page.getByRole('button', { name: /^Alle, 5\b/ })).toBeVisible()
  await shot(page, 'kan1207-brands-filtered-1600')
})

// The search placeholder is whole on the line in every UI language at 1440 px (§ i18n: no ellipsis on a label).
for (const language of ['de', 'fr', 'it', 'en'] as const) {
  test(`/catalogue?tab=brands: the search placeholder is whole in ${language} at 1440 px`, async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 })
    await serve(page)
    // Registered after the session's: answers first.
    await page.route('**/v1/me/preferences/ui', (route) => route.fulfill({ json: { payload: { uiLanguage: language } } }))
    await page.goto('/catalogue?tab=brands')
    await expect(page.locator('html')).toHaveAttribute('lang', new RegExp(`^${language}`))
    await expect(page.getByText('Volkswagen').first()).toBeVisible()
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
