import { expect } from '@playwright/test'
import { serveStaffSession, test } from './fixtures'

// KAN-1181 (F7; § i18n: no ellipsis on a label): the views-and-filters trigger was capped at
// 220 px and cut its label with «…» — «Toutes les offres et contr…» on Sales in French at
// 1440 px. A view's name is shown whole, in each UI language.
//
// KAN-1205, KAN-1206, KAN-1207: every grid's views are tabs of the toolbar line now; the last trigger (a supplier's
// articles tab) left with the record-tab grids' UIR-04 PR. The rule holds for the tabs: the standard tab and an own
// view with a long name, each whole on one line at 1440 px, never cut with «…».
const PATH = '/parts/suppliers/c-1?tab=articles'
const OWN_VIEW_NAME = 'Lagerartikel mit Bremsen, Filtern und Wischern'

const SUPPLIER = {
  contactId: 'c-1', name: 'Teile Muster AG', isSupplier: true, accountNumber: '104482', orderCutoff: null, shopUrl: null,
  orderEmail: null, deliveryTimes: null, returnDays: 30, oldPartsReturnDays: null, version: 1,
}

for (const language of ['de', 'fr', 'it', 'en'] as const) {
  test(`the view tabs on ${PATH} are whole in ${language}`, async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 })
    // An own view, where `useSavedViews` reads it first (this user's local mirror).
    await page.addInitScript((name) => {
      window.localStorage.setItem(
        'dms.preferences.views.parts.supplier.articles@user-1',
        JSON.stringify({ schemaVersion: 1, views: [{ id: 'v-1', name, snapshot: { filters: [] } }] }),
      )
    }, OWN_VIEW_NAME)
    await serveStaffSession(page)
    await page.route('**/v1/dealerships/*/parts/suppliers/c-1', (route) => route.fulfill({ json: SUPPLIER }))
    await page.route('**/v1/dealerships/*/parts/articles?**', (route) =>
      route.fulfill({ json: { items: [], nextCursor: null, total: 0, totalIsEstimate: false } }),
    )
    // Registered after the session's: answers first.
    await page.route('**/v1/me/preferences/ui', (route) => route.fulfill({ json: { payload: { uiLanguage: language } } }))
    await page.goto(PATH)
    await expect(page.locator('html')).toHaveAttribute('lang', new RegExp(`^${language}`))
    const tabs = page.locator('[data-view-tab]')
    await expect(tabs.filter({ hasText: OWN_VIEW_NAME })).toBeVisible({ timeout: 20_000 })
    const cut = await tabs.evaluateAll((elements) =>
      elements.map((el) => {
        const boxes = [el as HTMLElement, ...Array.from(el.querySelectorAll<HTMLElement>('*'))]
        return {
          text: el.textContent,
          ellipsis: boxes.some((e) => getComputedStyle(e).textOverflow === 'ellipsis' && e.scrollWidth > e.clientWidth + 1),
          clipped: boxes.some((e) => e.scrollWidth > e.clientWidth + 1 && getComputedStyle(e).overflow !== 'visible'),
          // One line: every rendered piece of the text (the name, the count in its smaller type) sits within a line's
          // height of the first; a wrapped name puts a piece a whole line lower.
          oneLine: (() => {
            const range = document.createRange()
            range.selectNodeContents(el)
            const centres = Array.from(range.getClientRects()).map((r) => r.top + r.height / 2)
            return centres.every((c) => Math.abs(c - centres[0]!) < 10)
          })(),
        }
      }),
    )
    expect(cut.length).toBeGreaterThanOrEqual(2)
    for (const tab of cut) {
      expect(tab.ellipsis, `${tab.text}: cut with «…»`).toBe(false)
      expect(tab.clipped, `${tab.text}: clipped`).toBe(false)
      // At 1440 px a view's name fits on one line.
      expect(tab.oneLine, `${tab.text}: wraps at 1440 px`).toBe(true)
    }
  })
}
