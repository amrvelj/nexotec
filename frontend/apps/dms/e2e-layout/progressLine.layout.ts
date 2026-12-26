import { expect, type Page } from '@playwright/test'
import { ORDER_ID, order } from '../src/modules/aftersales/test/serviceOrderFixtures'
import { serveStaffSession, test } from './fixtures'

// KAN-1266 (ADR-380 (9)): the order's seven steps are one line of equal steps. At 1024 px the seventh
// stood alone on a second row, «Rechnungsbereit» ran into its frame, and at 1280 px with the sidebar
// open its end lay under the next step.

/** Where each step stands, and how far its name's text keeps from the frame. */
const steps = (page: Page) =>
  page.locator('[data-step]').evaluateAll((tiles) =>
    tiles.map((tile) => {
      const box = tile.getBoundingClientRect()
      const text = document.createRange()
      text.selectNodeContents(tile.querySelector('[data-step-name]')!)
      const name = text.getBoundingClientRect()
      return {
        name: text.toString(),
        top: box.top,
        width: box.width,
        room: Math.min(name.left - box.left, box.right - name.right, name.top - box.top, box.bottom - name.bottom),
      }
    }),
  )

for (const language of ['de', 'fr', 'it', 'en'] as const) {
  test(`seven equal steps on one line, no name in its frame, in ${language}`, async ({ page }) => {
    await serveStaffSession(page)
    await page.route('**/v1/me/preferences/ui', (route) => route.fulfill({ json: { payload: { uiLanguage: language } } }))
    await page.route(`**/v1/service-orders/${ORDER_ID}`, (route) => route.fulfill({ json: order() }))
    await page.goto(`/aftersales/orders/${ORDER_ID}`)
    await expect(page.locator('html')).toHaveAttribute('lang', new RegExp(`^${language}`))
    await expect(page.locator('[data-step]')).toHaveCount(7)
    await page.evaluate(() => document.fonts.ready)
    // 1007: a 1024 px window whose scrollbar takes its own width.
    for (const width of [1007, 1024, 1280, 1440]) {
      await page.setViewportSize({ width, height: 900 })
      // The sidebar folds itself below 1280 px, animated.
      await page.waitForTimeout(400)
      const line = await steps(page)
      expect(new Set(line.map((step) => Math.round(step.top))).size, `rows at ${width} px`).toBe(1)
      expect(Math.max(...line.map((s) => s.width)) - Math.min(...line.map((s) => s.width)), `equal at ${width} px`).toBeLessThan(1)
      for (const step of line) expect(step.room, `«${step.name}» at ${width} px`).toBeGreaterThanOrEqual(8)
    }
  })
}
