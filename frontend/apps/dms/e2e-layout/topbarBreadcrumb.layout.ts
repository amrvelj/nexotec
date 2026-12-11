import { expect, test, type Page } from '@playwright/test'
import { serveStaffSession } from './fixtures'

// KAN-946 (Anto, 2026-12-11, option 1): at 1440 px the breadcrumb was cut
// («Stam… / Kon… / Erika E2E-Testpers…») while the space right of the search
// stood empty — the top bar gave both sides the same width to keep the search
// centred. The breadcrumb now takes that free space: the search stays centred
// while the trail fits and moves right only as far as a longer one needs; on a
// window too narrow for both, the ellipsis stays the last resort (KAN-301).

async function openIn(page: Page, language: string, path: string) {
  await serveStaffSession(page)
  await page.route('**/v1/me/preferences/ui', (route) => route.fulfill({ json: { payload: { uiLanguage: language } } }))
  await page.goto(path)
  await expect(page.locator('html')).toHaveAttribute('lang', new RegExp(`^${language}`))
  await expect(page.locator('[data-breadcrumb-segment]').last()).toBeVisible()
}

/** The segments whose text the bar cuts. */
function cutSegments(page: Page) {
  return page.locator('[data-breadcrumb] [title]').evaluateAll((labels) =>
    labels.filter((el) => el.scrollWidth > el.clientWidth + 1).map((el) => el.getAttribute('title')),
  )
}

/** Left and right distance of the search box from the bar's edges. */
async function searchSides(page: Page) {
  return page.locator('header').first().evaluate((bar) => {
    const search = bar.children[1].getBoundingClientRect()
    const box = bar.getBoundingClientRect()
    return { left: search.left - box.left, right: box.right - search.right }
  })
}

for (const language of ['de', 'fr', 'it', 'en'] as const) {
  test(`a long breadcrumb is whole at 1440 px in ${language}`, async ({ page }) => {
    await openIn(page, language, '/contacts/new')
    await expect.poll(() => page.locator('[data-breadcrumb-segment]').count()).toBeGreaterThanOrEqual(4)
    expect(await cutSegments(page)).toEqual([])
  })
}

test('a short breadcrumb leaves the search centred', async ({ page }) => {
  await openIn(page, 'de', '/contacts')
  const { left, right } = await searchSides(page)
  expect(Math.abs(left - right)).toBeLessThanOrEqual(1)
})

test('a window too narrow for both still cuts the trail, never the search', async ({ page }) => {
  await page.setViewportSize({ width: 1024, height: 768 })
  await openIn(page, 'fr', '/contacts/new')
  await expect.poll(() => page.locator('[data-breadcrumb-segment]').count()).toBeGreaterThanOrEqual(4)
  const search = await page.locator('header').first().evaluate((bar) => bar.children[1].getBoundingClientRect().width)
  expect(search).toBeGreaterThanOrEqual(400)
  const bar = await page.locator('header').first().evaluate((el) => ({ scroll: el.scrollWidth, client: el.clientWidth }))
  expect(bar.scroll).toBeLessThanOrEqual(bar.client + 1)
})
