import { expect, test, type Page } from '@playwright/test'
import { serveStaffSession } from './fixtures'

// KAN-946 (Anto, 2026-12-11, option 1): at 1440 px the breadcrumb on Contact
// 360 was cut («Stam… / Kon… / Erika E2E-Testpers…») while the space right of
// the search stood empty — the top bar gave both sides the same width to keep
// the search centred. The breadcrumb now takes that free space: the search
// stays centred while the trail fits and moves right only as far as a longer
// one needs; on a window too narrow for both, the leading segments are cut
// first, the ellipsis the last resort (KAN-301).

// A contact as Contact 360 reads it: enough for its header and breadcrumb.
const CONTACT = {
  id: 'c1', contactNumber: 'K-000002', contactType: 'individual', firstName: 'Erika', lastName: 'E2E-Testperson',
  companyName: null, roles: [], lifecycleStatus: 'customer', version: 1,
  createdAt: '2026-01-01T00:00:00Z', updatedAt: '2026-01-01T00:00:00Z',
}

async function openIn(page: Page, language: string, path: string, segments: number) {
  await serveStaffSession(page)
  // Registered after the session's: answered first.
  await page.route('**/v1/me/preferences/ui', (route) => route.fulfill({ json: { payload: { uiLanguage: language } } }))
  await page.route('**/v1/contacts/c1', (route) => route.fulfill({ json: CONTACT }))
  await page.goto(path)
  await expect(page.locator('html')).toHaveAttribute('lang', new RegExp(`^${language}`))
  // The page's own trail, not the lazy-load placeholder: the root icon and its segments.
  await expect(page.locator('[data-breadcrumb-segment]')).toHaveCount(segments)
}

/** The titles of the segments whose text the bar cuts, first to last. */
function cutSegments(page: Page) {
  return page.locator('[data-breadcrumb] [title]').evaluateAll((labels) =>
    labels.filter((el) => el.scrollWidth > el.clientWidth + 1).map((el) => el.getAttribute('title')),
  )
}

/** The search box's distance from the bar's content edges, and the bar's column gap. */
function searchSides(page: Page) {
  return page.locator('header').first().evaluate((bar) => {
    const style = getComputedStyle(bar)
    const box = bar.getBoundingClientRect()
    const search = bar.children[1].getBoundingClientRect()
    return {
      left: search.left - box.left - parseFloat(style.paddingLeft),
      right: box.right - parseFloat(style.paddingRight) - search.right,
      gap: parseFloat(style.columnGap),
      width: search.width,
    }
  })
}

for (const language of ['de', 'fr', 'it', 'en'] as const) {
  test(`Contact 360's breadcrumb is whole at 1440 px in ${language}`, async ({ page }) => {
    await openIn(page, language, '/contacts/c1', 4)
    await expect(page.locator('[data-breadcrumb-segment]').last()).toContainText('Erika E2E-Testperson')
    expect(await cutSegments(page)).toEqual([])
  })
}

test('a trail that fits leaves the search centred', async ({ page }) => {
  // «Stammdaten / Kontakte / Neuer Kontakt» fits beside the search at 1440 px.
  await openIn(page, 'de', '/contacts/new', 4)
  expect(await cutSegments(page)).toEqual([])
  const { left, right } = await searchSides(page)
  expect(Math.abs(left - right)).toBeLessThanOrEqual(1)
})

test('a window too narrow for both: the search moves right first, then the leading segment is cut, the last one stays whole', async ({ page }) => {
  await page.setViewportSize({ width: 1024, height: 768 })
  await openIn(page, 'fr', '/contacts/c1', 4)
  const sides = await searchSides(page)
  expect(sides.width).toBe(560)
  // The free space right of the search is all taken: only the column gap is left.
  expect(sides.right).toBeLessThanOrEqual(sides.gap + 1)
  const cut = await cutSegments(page)
  expect(cut.length).toBeGreaterThan(0)
  expect(cut).not.toContain('Erika E2E-Testperson')
  expect(await page.locator('[data-breadcrumb-segment]').last().locator('[title]').evaluate((el) => el.scrollWidth <= el.clientWidth + 1)).toBe(true)
})
