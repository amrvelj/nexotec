import { expect, type Locator } from '@playwright/test'
import type { BillingRead, ServiceOrderRead, TimeToBillChoose } from '../src/api/types'
import { ORDER_ID, order } from '../src/modules/aftersales/test/serviceOrderFixtures'
import { serveStaffSession, test } from './fixtures'

// KAN-1266: «Wahl öffnen» came behind the time pills of «Abschluss» only once a choice was saved, and
// the row stands at its right end: the pills moved left under the pointer, so a second press on the
// spot of «Angeboten» changed the choice to «Angerechnet», another time than the one pressed; where
// the row wrapped, every row below moved down. Here, in a real browser (jsdom lays nothing out).

const TIMES = ['Bremsen vorne ersetzen', 'Ölwechsel'].map((text, index) => ({
  positionId: `pos-${index + 1}`, jobId: 'job-1', jobName: 'Service', jobAdditionNumber: null, text, done: true, timeUnit: 'hours',
  offeredMinutes: '90.00', countedMinutes: '37.00', countedBeforeFailMinutes: null,
  proposalCountedMinutes: '45.00', proposalCountedBeforeFailMinutes: null, chosen: null,
})) as BillingRead['times']

const STAY: NonNullable<ServiceOrderRead['stay']> = {
  id: 'stay-1', arrivedAt: '2026-11-27T07:30:00Z', arrivedBy: 'user-1', arrivedByLabel: 'Sandra Keller', arrivalChannel: 'desk',
  arrivalMileage: 63100, previousMileage: 63000, mileageBelowPrevious: false, keyTag: null, parkingPlace: null, remark: null,
  departedAt: null, orders: [{ id: ORDER_ID, orderNumber: 'WA-2026-0406', state: 'accepted' }],
}

async function box(of: Locator) {
  const found = await of.boundingBox()
  if (found === null) throw new Error('not on screen')
  return found
}

for (const width of [1024, 1440, 1536, 1920]) {
  test(`a time pill stays under the pointer that pressed it, and so do the rows below (${width} px)`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 })
    const current: BillingRead = {
      orderId: ORDER_ID, version: 7, readyForBilling: false, stops: [], warnings: [], times: TIMES, stepMinutes: 15,
      totals: { net: '225.00', vatLines: [{ rate: '8.10', net: '225.00', vat: '18.23' }], vat: '18.23', total: '243.23', rounding: '0.02', roundedTotal: '243.25' },
      costCeiling: null, package: null, packageVersions: [],
      paymentTerms: { code: null, days: 30, source: 'dealership_default', locked: false, contactCode: null, orderCode: null },
    }
    const writes: string[] = []
    await serveStaffSession(page, { writableCapabilities: ['service_orders'] })
    await page.route(`**/v1/service-orders/${ORDER_ID}`, (route) =>
      route.fulfill({ json: order({ stay: STAY, workshopStatus: 'work_done', qualityCheckRefusal: 'service_order_check_not_needed' }) }))
    await page.route('**/v1/service-orders/*/clocks', (route) => route.fulfill({ json: [] }))
    await page.route('**/v1/service-orders/*/billing', (route) => route.fulfill({ json: current }))
    await page.route('**/v1/service-orders/*/positions/*/time-to-bill', (route) => {
      const positionId = route.request().url().split('/').at(-2)
      const body = route.request().postDataJSON() as TimeToBillChoose | null
      writes.push([route.request().method(), positionId, body?.choice].filter(Boolean).join(' '))
      current.version += 1
      current.times = current.times.map((time) =>
        time.positionId === positionId
          ? { ...time, chosen: body ? { choice: body.choice, minutes: '90.00', chosenAt: '2026-12-01T10:00:00Z', chosenBy: 'user-1' } : null }
          : time)
      return route.fulfill({ json: current })
    })

    await page.goto(`/aftersales/orders/${ORDER_ID}/closing`)
    const pills = page.getByRole('button', { name: 'Angeboten 1 h 30 min', exact: true })
    await expect(pills).toHaveCount(2)
    const [pressed, below] = [await box(pills.first()), await box(pills.last())]
    const press = () => page.mouse.click(pressed.x + pressed.width / 2, pressed.y + pressed.height / 2)

    await press()
    await expect(pills.first()).toHaveAttribute('aria-pressed', 'true')
    await expect(page.getByRole('button', { name: 'Wahl öffnen' })).toBeEnabled()
    if (process.env.KAN1266_SCREENSHOT_DIR) await page.screenshot({ path: `${process.env.KAN1266_SCREENSHOT_DIR}/kan1266-times-${width}.png` })
    expect(await box(pills.first())).toEqual(pressed)
    expect(await box(pills.last())).toEqual(below)

    // The same spot again: the choice made is pressed once more, which changes nothing.
    await press()
    await page.waitForTimeout(300)
    expect(writes).toEqual(['PUT pos-1 offered'])
  })
}
