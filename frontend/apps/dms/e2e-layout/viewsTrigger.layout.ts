import { expect } from '@playwright/test'
import { serveStaffSession, test } from './fixtures'

// KAN-1181 (F7; § i18n: no ellipsis on a label): the views-and-filters trigger was capped at
// 220 px and cut its label with «…» — «Toutes les offres et contr…» on Sales in French at
// 1440 px. On every list grid, in each UI language, the trigger shows the applied view's name
// whole.

// KAN-1205, KAN-1206, KAN-1207: /stock, /contacts and /sales left the list — their views are tabs of the toolbar line, no trigger.
const LISTS = ['/vehicles', '/valuations', '/administration/users'] as const

for (const language of ['de', 'fr', 'it', 'en'] as const) {
  for (const path of LISTS) {
    test(`the views trigger on ${path} is whole in ${language}`, async ({ page }) => {
      await serveStaffSession(page)
      // Registered after the session's: answers first.
      await page.route('**/v1/me/preferences/ui', (route) => route.fulfill({ json: { payload: { uiLanguage: language } } }))
      await page.goto(path)
      await expect(page.locator('html')).toHaveAttribute('lang', new RegExp(`^${language}`))
      const label = page.locator('[data-views-trigger-label]').first()
      await expect(label).toBeVisible({ timeout: 20_000 })
      const cut = await label.evaluate((el) => {
        const style = getComputedStyle(el)
        return {
          text: el.textContent,
          ellipsis: style.textOverflow === 'ellipsis',
          clipped: el.scrollWidth > el.clientWidth + 1 || el.scrollHeight > el.clientHeight + 1,
          oneLine: el.getClientRects().length <= 1 && el.getBoundingClientRect().height < 30,
        }
      })
      expect(cut.ellipsis, `${cut.text}: text-overflow`).toBe(false)
      expect(cut.clipped, `${cut.text}: clipped`).toBe(false)
      // At 1440 px every list's own name fits on one line.
      expect(cut.oneLine, `${cut.text}: wraps at 1440 px`).toBe(true)
    })
  }
}
