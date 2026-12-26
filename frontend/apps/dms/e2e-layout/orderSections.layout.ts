import { expect, type Page } from '@playwright/test'
import type { BillingRead, OrderClockRead } from '../src/api/types'
import { LABOUR_BY_TIME, ORDER_ID, order } from '../src/modules/aftersales/test/serviceOrderFixtures'
import { serveStaffSession, test } from './fixtures'

// KAN-1266 criterion 3: the address of a former tab opens the order page at that section. A folded
// section was scrolled to before it was open, so the page stopped short of it; and «Arbeit & Zeit»
// grows once more when its clocks arrive. In a real browser, as jsdom lays nothing out.

const TOP_BAR = 60
const HEIGHTS = [768, 900]

const clock = (id: string, userLabel: string): OrderClockRead => ({
  id, serviceOrderId: ORDER_ID, orderNumber: 'WA-2026-0406', jobId: 'job-1', jobName: 'Jahresservice Flotte', jobAdditionNumber: null,
  positionId: LABOUR_BY_TIME.id, positionText: LABOUR_BY_TIME.text, userId: `user-${id}`, userLabel,
  startedAt: '2026-12-01T07:35:00Z', stoppedAt: '2026-12-01T08:15:00Z', stopCause: 'by_person', clockedMinutes: '40.00', countedMinutes: '40.00',
  countedTimeFactor: null, corrections: [],
})
const CLOCKS = ['Dragan Petrović', 'Marc Perrin', 'Livia Baumann', 'Reto Frei'].map((name, index) => clock(`clock-${index}`, name))

const BILLING: BillingRead = {
  orderId: ORDER_ID, version: 7, readyForBilling: false, stops: [], warnings: [], stepMinutes: 15, times: [],
  totals: { net: '225.00', vatLines: [{ rate: '8.10', net: '225.00', vat: '18.23' }], vat: '18.23', total: '243.23', rounding: '0.02', roundedTotal: '243.25' },
  costCeiling: null, package: null, packageVersions: [],
  paymentTerms: { code: null, days: 30, source: 'dealership_default', locked: false, contactCode: null, orderCode: null },
}

/** Opens the page at the section; the clocks are answered when the returned function is called. */
async function openAt(page: Page, tab: string): Promise<() => void> {
  let answer = () => {}
  const asked = new Promise<void>((resolve) => (answer = resolve))
  await serveStaffSession(page, { writableCapabilities: ['service_orders'] })
  await page.route(`**/v1/service-orders/${ORDER_ID}`, (route) => route.fulfill({ json: order() }))
  await page.route('**/v1/service-orders/*/billing', (route) => route.fulfill({ json: BILLING }))
  await page.route('**/v1/service-orders/*/clocks', async (route) => {
    await asked
    await route.fulfill({ json: CLOCKS })
  })
  await page.goto(`/aftersales/orders/${ORDER_ID}?tab=${tab}`)
  await expect(page.locator(`[data-section="${tab}"]`).getByRole('button', { expanded: true }).first()).toBeVisible()
  await page.evaluate(() => document.fonts.ready)
  return answer
}

/** Where the section begins, and how far the page is and could still be scrolled. */
const place = (page: Page, tab: string) =>
  page.locator(`[data-section="${tab}"]`).evaluate((section) => {
    let scroller = section.parentElement
    while (scroller && scroller !== document.documentElement && !(scroller.scrollHeight > scroller.clientHeight && /auto|scroll/.test(getComputedStyle(scroller).overflowY))) {
      scroller = scroller.parentElement
    }
    const box = scroller ?? document.documentElement
    return { top: Math.round(section.getBoundingClientRect().top), scrolled: Math.round(box.scrollTop), left: Math.round(box.scrollHeight - box.clientHeight - box.scrollTop) }
  })

/** At the top of the window, or as near to it as the page goes. */
const standsAt = (page: Page, tab: string) =>
  expect
    .poll(async () => {
      const { top, left } = await place(page, tab)
      return top <= TOP_BAR + 30 || left <= 1 ? 'reached' : `${top} px from the top, ${left} px left to scroll`
    })
    .toBe('reached')

for (const height of HEIGHTS) {
  for (const tab of ['overview', 'planning', 'work']) {
    test(`?tab=${tab} stands at its section, also when the clocks come late (${height} px)`, async ({ page }) => {
      await page.setViewportSize({ width: 1440, height })
      const answer = await openAt(page, tab)
      await standsAt(page, tab)
      answer()
      if (tab === 'work') await expect(page.getByText('Reto Frei')).toBeAttached()
      await page.waitForTimeout(300)
      await standsAt(page, tab)
      if (process.env.KAN1266_SCREENSHOT_DIR) {
        await page.screenshot({ path: `${process.env.KAN1266_SCREENSHOT_DIR}/kan1266-section-${tab}-${height}.png` })
      }
    })
  }
}

test('once the reader has scrolled, a section that grows moves the page no more', async ({ page }) => {
  const answer = await openAt(page, 'work')
  await standsAt(page, 'work')
  await page.mouse.move(720, 400)
  await page.mouse.wheel(0, -2000)
  await expect.poll(async () => (await place(page, 'work')).scrolled).toBe(0)
  answer()
  await expect(page.getByText('Reto Frei')).toBeAttached()
  await page.waitForTimeout(300)
  expect((await place(page, 'work')).scrolled).toBe(0)
})
