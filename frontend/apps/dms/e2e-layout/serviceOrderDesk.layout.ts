import { expect, type Page } from '@playwright/test'
import type { BillingRead, ServiceOrderHistoryRead, ServiceOrderRead, StayRead } from '../src/api/types'
import { ORDER_ID, order } from '../src/modules/aftersales/test/serviceOrderFixtures'
import { serveStaffSession, test } from './fixtures'

// KAN-1333 (full check of staging, 22.12.2026), in a real browser, where focus and scrolling are
// real: «Erledigt für …» and «Zeit nachtragen» opened with the technician list over the fields below
// it; «Rechnungsbereit» refused for its stops showed two red boxes, the listing one out of view.

test.use({ viewport: { width: 1440, height: 700 } })

const STAY: StayRead = {
  id: 'stay-1', arrivedAt: '2026-12-22T07:30:00Z', arrivedBy: 'user-1', arrivedByLabel: 'Sandra Keller', arrivalChannel: 'desk',
  arrivalMileage: 42180, previousMileage: 41000, mileageBelowPrevious: false, keyTag: '12', parkingPlace: 'P4', remark: null,
  departedAt: null, orders: [{ id: ORDER_ID, orderNumber: 'WA-2026-0406', state: 'accepted' }],
}

const TIMES: BillingRead['times'] = Array.from({ length: 8 }, (_, index) => ({
  positionId: `pos-${index}`, jobId: 'job-1', jobName: 'Service', jobAdditionNumber: null, text: `Arbeit ${index + 1}`, done: true, timeUnit: 'hours',
  offeredMinutes: '90.00', countedMinutes: '37.00', countedBeforeFailMinutes: null,
  proposalCountedMinutes: '45.00', proposalCountedBeforeFailMinutes: null, chosen: null,
}))

const BILLING: BillingRead = {
  orderId: ORDER_ID, version: 3, readyForBilling: false, warnings: [], times: TIMES, stepMinutes: 15,
  stops: [
    { reason: 'service_order_billing_work_not_done', message: 'x', jobIds: [], positionIds: [] },
    { reason: 'service_order_billing_time_not_chosen', message: 'x', jobIds: [], positionIds: [] },
  ],
  totals: { net: '434.85', vatLines: [{ rate: '8.10', net: '434.85', vat: '35.22' }], vat: '35.22', total: '470.07', rounding: '-0.02', roundedTotal: '470.05' },
  costCeiling: null,
  paymentTerms: { code: null, days: 30, source: 'dealership_default', locked: false, contactCode: null, orderCode: null },
  package: null,
  packageVersions: [],
}

const entry = (id: string, action: string, createdAt: string, after: Record<string, unknown>) =>
  ({ id, action, actorId: 'user-1', actorLabel: 'Sandra Keller', before: null, after, reason: null, createdAt })

const HISTORY: ServiceOrderHistoryRead = {
  items: [
    entry('h-1', 'service_order_car_arrived', '2026-12-22T07:30:00Z', { stayId: 'stay-1', mileage: 42180, previousMileage: 41000, keyTag: '12', parkingPlace: 'P4', remark: 'Kratzer hinten links' }),
    entry('h-2', 'service_order_handed_over', '2026-12-22T15:30:00Z', {
      stayId: 'stay-1', kind: 'handover', departedAt: '2026-12-22T15:30:00Z', takenBy: { kind: 'contact', contactId: 'c', name: 'Nicola Croci' },
      keyHandedOver: true, keyTag: '12', mileage: 42195, previousMileage: 42180, paymentReceived: true, payment: { amount: '470.05', method: 'card' },
    }),
  ],
}

async function openOrder(page: Page, current: ServiceOrderRead, tab = 'work'): Promise<void> {
  await serveStaffSession(page, { writableCapabilities: ['service_orders'] })
  await page.route(`**/v1/service-orders/${ORDER_ID}`, (route) => route.fulfill({ json: current }))
  await page.route(`**/v1/service-orders/${ORDER_ID}/clocks`, (route) => route.fulfill({ json: [] }))
  await page.route(`**/v1/service-orders/${ORDER_ID}/billing`, (route) => route.fulfill({ json: BILLING }))
  await page.route(`**/v1/service-orders/${ORDER_ID}/history`, (route) => route.fulfill({ json: HISTORY }))
  await page.route(`**/v1/service-orders/${ORDER_ID}/ready-for-billing`, (route) =>
    route.fulfill({ status: 409, json: { error: { code: 'conflict', message: 'x', details: { reason: 'service_order_not_ready_for_billing', stops: [] } } } }),
  )
  await page.route('**/v1/contacts/advisor-options**', (route) =>
    route.fulfill({ json: { items: [{ id: 'user-marco', label: 'Marco Mechaniker' }, { id: 'user-lea', label: 'Lea Technik' }] } }),
  )
  await page.goto(`/aftersales/orders/${ORDER_ID}?tab=${tab}`)
}

async function shot(page: Page, name: string): Promise<void> {
  if (process.env.KAN1333_SCREENSHOTS) await page.screenshot({ path: `${process.env.KAN1333_SCREENSHOTS}/${name}.png` })
}

for (const [action, title, file] of [
  ['Erledigt für …', 'Erledigt für einen Techniker', 'done-for'],
  ['Zeit nachtragen', 'Zeit nachtragen', 'add-time'],
]) {
  test(`«${action}» opens on the technician with nothing over the fields below`, async ({ page }) => {
    await openOrder(page, order(), 'work')
    await page.getByRole('main').getByRole('button', { name: action }).first().click()
    const dialog = page.getByRole('dialog', { name: title })
    const technician = dialog.getByLabel('Techniker')
    await expect(technician).toBeFocused()
    // Past the dialog's opening transition and its second focus pass.
    await page.waitForTimeout(400)
    await expect(technician).toBeFocused()
    await expect(page.getByRole('option')).toHaveCount(0)
    await shot(page, file)
    await technician.click()
    await expect(page.getByRole('option', { name: 'Marco Mechaniker' })).toBeVisible()
  })
}

test('«Rechnungsbereit» refused for a stop that came up since shows the stops once, in view', async ({ page }) => {
  // KAN-1266: «Abschluss» is a page of its own, and with a stop on screen its button goes there without
  // asking the server. So the stop comes up between the read and the press.
  const chosen = { choice: 'counted' as const, minutes: '45.00', chosenAt: '2026-12-22T15:00:00Z', chosenBy: 'user-1' }
  let current: BillingRead = { ...BILLING, stops: [], times: TIMES.map((time) => ({ ...time, chosen })) }
  await openOrder(page, order({ stay: STAY, workshopStatus: 'work_done', qualityCheckRefusal: 'service_order_check_not_needed' }))
  await page.route(`**/v1/service-orders/${ORDER_ID}/billing`, (route) => route.fulfill({ json: current }))
  await page.goto(`/aftersales/orders/${ORDER_ID}/closing`)
  await page.getByRole('button', { name: 'Angeboten 1 h 30 min', exact: true }).last().scrollIntoViewIfNeeded()
  await page.getByRole('button', { name: 'Rechnungsbereit', exact: true }).click()
  current = { ...current, stops: [{ reason: 'service_order_billing_work_not_done', message: 'x', jobIds: [], positionIds: [] }] }
  await page.getByRole('dialog').getByRole('button', { name: 'Rechnungsbereit', exact: true }).click()
  const stops = page.getByTestId('billing-stops')
  await expect(stops).toBeFocused()
  await expect(stops).toBeInViewport({ ratio: 1 })
  await expect(page.getByRole('main').getByRole('alert')).toHaveCount(1)
  await shot(page, 'billing-stops')
})

test('after the handover the header carries no main button and the history says what happened', async ({ page }) => {
  await openOrder(page, order({ state: 'ready_for_billing', workshopStatus: 'handed_over', stay: { ...STAY, departedAt: '2026-12-22T15:30:00Z' } }), 'history')
  const header = page.locator('[data-record-header]')
  await expect(page.getByTestId('history-entry').first()).toContainText('Abgeholt von: Nicola Croci · Auftraggeber')
  await expect(header.locator('button[data-variant="filled"]')).toHaveCount(0)
  await expect(header.getByRole('button', { name: 'Fahrzeug übergeben' })).toHaveCount(0)
  await shot(page, 'handed-over-history')
})
