import { expect, type Page } from '@playwright/test'
import { ORDER_ID, order } from '../src/modules/aftersales/test/serviceOrderFixtures'
import { serveStaffSession, test } from './fixtures'

// KAN-910 (criterion 37), KAN-1266: on the pages with a longer breadcrumb «+ Neu» gave way first — it
// lost its word, became an empty square, and at 1024 px lay over the search. The button now keeps its
// width and the breadcrumb gives way: the group and the menu before the last segment.

const PAGES = [
  '/administration/business/read-access',
  '/administration/business/contact-groups',
  '/administration/workshop/planner-resources',
  `/aftersales/orders/${ORDER_ID}/closing`,
]

async function openIn(page: Page, language: string, path: string) {
  await page.goto(path)
  await expect(page.locator('html')).toHaveAttribute('lang', new RegExp(`^${language}`))
  // The page's own trail: the root icon and three segments.
  await expect(page.locator('[data-breadcrumb-segment]')).toHaveCount(4)
}

/** What the bar shows: the button beside the search, and each segment after the root icon. */
const topbar = (page: Page) =>
  page.locator('header').first().evaluate((bar) => {
    const box = (el: Element) => el.getBoundingClientRect()
    const cut = (el: Element) => el.scrollWidth > el.clientWidth + 1
    const button = bar.querySelector('[data-topbar-actions] button')!
    const search = box(bar.children[1])
    return {
      wordCut: cut(button.querySelector('.mantine-Button-label')!),
      gap: parseFloat(getComputedStyle(bar).columnGap),
      searchToButton: box(button).left - search.right,
      buttonToEnd: box(bar).right - parseFloat(getComputedStyle(bar).paddingRight) - box(button).right,
      searchWidth: search.width,
      sideways: document.documentElement.scrollWidth - document.documentElement.clientWidth,
      trailToSearch: search.left - box(bar.querySelector('[data-breadcrumb]')!).right,
      segments: [...bar.querySelectorAll('[data-breadcrumb-segment]')].slice(1).map((segment) => {
        const text = segment.querySelector('[title]')!
        return { cut: cut(text.closest('a') ?? text), atItsLeast: box(segment).width <= parseFloat(getComputedStyle(segment).minWidth) + 1 }
      }),
    }
  })

for (const language of ['de', 'fr'] as const) {
  for (const width of [1024, 1280]) {
    test(`«+ Neu» is whole beside a long breadcrumb in ${language} at ${width} px`, async ({ page }) => {
      await page.setViewportSize({ width, height: 768 })
      await serveStaffSession(page, { writableCapabilities: ['contacts', 'service_orders'] })
      await page.route('**/v1/me/preferences/ui', (route) => route.fulfill({ json: { payload: { uiLanguage: language } } }))
      await page.route(`**/v1/service-orders/${ORDER_ID}`, (route) => route.fulfill({ json: order({ orderNumber: 'SA-2026-00008' }) }))
      await page.route(`**/v1/service-orders/${ORDER_ID}/billing`, (route) => route.fulfill({ status: 404, json: { error: { code: 'not_found', message: 'x' } } }))
      await page.route('**/v1/dealerships/*/setting-areas/**', (route) => route.fulfill({ json: { settings: [], locations: [], showsLocations: false } }))
      for (const path of PAGES) {
        await openIn(page, language, path)
        const bar = await topbar(page)
        expect(bar.wordCut, `${path}: the button's word`).toBe(false)
        expect(bar.searchToButton, `${path}: the search ends before the button`).toBeGreaterThanOrEqual(bar.gap - 1)
        expect(Math.abs(bar.buttonToEnd), `${path}: the button ends with the bar`).toBeLessThanOrEqual(1)
        expect(bar.trailToSearch, `${path}: the breadcrumb ends before the search`).toBeGreaterThanOrEqual(bar.gap - 1)
        // The group and the menu are down to their least before the last segment loses anything.
        const [group, menu, last] = bar.segments
        if (last.cut) expect([group.atItsLeast, menu.atItsLeast], `${path}: the last segment gives way last`).toEqual([true, true])
        if (width === 1280) expect(last.cut, `${path}: the last segment`).toBe(false)
      }
    })
  }
}

// Below the supported 1280 px (a zoomed window, say) «+ Neu» keeps its width as well: there the search
// gives way, so the bar is never wider than the window and the shell never scrolls sideways.
for (const language of ['de', 'fr', 'it', 'en'] as const) {
  test(`in a narrow window the search gives way, never the edge of the window, in ${language}`, async ({ page }) => {
    await serveStaffSession(page, { writableCapabilities: ['contacts', 'service_orders'] })
    await page.route('**/v1/me/preferences/ui', (route) => route.fulfill({ json: { payload: { uiLanguage: language } } }))
    await openIn(page, language, '/administration/business/contact-groups')
    for (const width of [640, 700, 768, 820, 880, 912, 960, 1024]) {
      await page.setViewportSize({ width, height: 768 })
      await page.waitForTimeout(400) // the sidebar folds in a transition
      const bar = await topbar(page)
      expect(bar.sideways, `${width} px: px the page scrolls sideways`).toBe(0)
      expect(bar.wordCut, `${width} px: the button's word`).toBe(false)
      expect(Math.abs(bar.buttonToEnd), `${width} px: the button ends with the bar`).toBeLessThanOrEqual(1)
      expect(bar.searchToButton, `${width} px: the search ends before the button`).toBeGreaterThanOrEqual(bar.gap - 1)
      expect(bar.trailToSearch, `${width} px: the breadcrumb ends before the search`).toBeGreaterThanOrEqual(bar.gap - 1)
      if (width === 1024) expect(bar.searchWidth, 'the search at 1024 px').toBe(560)
    }
  })
}
