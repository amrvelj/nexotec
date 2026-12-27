import { expect, type Locator, type Page } from '@playwright/test'
import type { BillingRead, ServiceOrderRead, TimeToBillChoose, TimeToBillRead } from '../src/api/types'
import { ORDER_ID, order } from '../src/modules/aftersales/test/serviceOrderFixtures'
import { serveStaffSession, test } from './fixtures'

// KAN-1266: a press on a time pill of «Abschluss» is saved at once, so nothing may move under the
// pointer that pressed: the same spot pressed again changed the choice to another time than the one
// pressed, or the time of another position. What moved the pills: «Wahl öffnen», which came only
// once a choice was saved; the minutes «Andere» names only while it is the choice, as the row stood
// at its right end; and a warning of the billing above the card, which can come with the choice.
// Here, in a real browser (jsdom lays nothing out).

const STAY: NonNullable<ServiceOrderRead['stay']> = {
  id: 'stay-1', arrivedAt: '2026-11-27T07:30:00Z', arrivedBy: 'user-1', arrivedByLabel: 'Sandra Keller', arrivalChannel: 'desk',
  arrivalMileage: 63100, previousMileage: 63000, mileageBelowPrevious: false, keyTag: null, parkingPlace: null, remark: null,
  departedAt: null, orders: [{ id: ORDER_ID, orderNumber: 'WA-2026-0406', state: 'accepted' }],
}

const chosen = (choice: TimeToBillChoose['choice'], minutes: string): TimeToBillRead['chosen'] =>
  ({ choice, minutes, chosenAt: '2026-12-01T10:00:00Z', chosenBy: 'user-1' })

const finding = (reason: string) => ({ reason: `service_order_billing_${reason}`, message: 'x', jobIds: [], positionIds: [] })

/** Opens «Abschluss» with two positions by time, each with the choice given, the second with more time
 * counted than offered; every write is noted. `warningsOf` is what the server hints at, asked anew at
 * each answer. */
async function openClosing(
  page: Page,
  choices: [TimeToBillRead['chosen'], TimeToBillRead['chosen']],
  warningsOf: (times: BillingRead['times']) => BillingRead['warnings'] = () => [],
  stops: BillingRead['stops'] = [],
  refuses: () => boolean = () => false,
): Promise<string[]> {
  const current: BillingRead = {
    orderId: ORDER_ID, version: 7, readyForBilling: false, stops, warnings: [], stepMinutes: 15,
    times: [
      { text: 'Bremsen vorne ersetzen', countedMinutes: '37.00', proposalCountedMinutes: '45.00' },
      { text: 'Ölwechsel', countedMinutes: '110.00', proposalCountedMinutes: '120.00' },
    ].map((position, index) => ({
      ...position, positionId: `pos-${index + 1}`, jobId: 'job-1', jobName: 'Service', jobAdditionNumber: null, done: true, timeUnit: 'hours',
      offeredMinutes: '90.00', countedBeforeFailMinutes: null, proposalCountedBeforeFailMinutes: null, chosen: choices[index],
    })),
    totals: { net: '225.00', vatLines: [{ rate: '8.10', net: '225.00', vat: '18.23' }], vat: '18.23', total: '243.23', rounding: '0.02', roundedTotal: '243.25' },
    costCeiling: null, package: null, packageVersions: [],
    paymentTerms: { code: null, days: 30, source: 'dealership_default', locked: false, contactCode: null, orderCode: null },
  }
  current.warnings = warningsOf(current.times)
  const writes: string[] = []
  await serveStaffSession(page, { writableCapabilities: ['service_orders'] })
  await page.route(`**/v1/service-orders/${ORDER_ID}`, (route) =>
    route.fulfill({ json: order({ stay: STAY, workshopStatus: 'work_done', qualityCheckRefusal: 'service_order_check_not_needed' }) }))
  await page.route('**/v1/service-orders/*/clocks', (route) => route.fulfill({ json: [] }))
  await page.route('**/v1/service-orders/*/billing', (route) => route.fulfill({ json: current }))
  await page.route('**/v1/service-orders/*/positions/*/time-to-bill', (route) => {
    const positionId = route.request().url().split('/').at(-2)
    const body = route.request().postDataJSON() as TimeToBillChoose | null
    writes.push([route.request().method(), positionId, body?.choice, body?.replace && 'replace'].filter(Boolean).join(' '))
    if (refuses()) return route.fulfill({ status: 409, json: { error: { code: 'conflict', message: 'x', details: { currentVersion: 8 } } } })
    current.version += 1
    current.times = current.times.map((time) =>
      time.positionId === positionId
        ? { ...time, chosen: body ? chosen(body.choice, body.minutes ?? (body.choice === 'counted' ? time.proposalCountedMinutes : time.offeredMinutes)) : null }
        : time)
    current.warnings = warningsOf(current.times)
    return route.fulfill({ json: current })
  })
  await page.goto(`/aftersales/orders/${ORDER_ID}/closing`)
  await expect(page.getByRole('button', { name: 'Angeboten 1 h 30 min', exact: true })).toHaveCount(2)
  await page.evaluate(() => document.fonts.ready)
  return writes
}

async function box(of: Locator) {
  const found = await of.boundingBox()
  if (found === null) throw new Error('not on screen')
  return found
}

async function shot(page: Page, name: string) {
  if (!process.env.KAN1266_SCREENSHOT_DIR) return
  await page.waitForTimeout(400) // the buttons' own fade out of «saving»
  await page.screenshot({ path: `${process.env.KAN1266_SCREENSHOT_DIR}/kan1266-${name}.png` })
}

const WIDTHS = [1024, 1440, 1536, 1920]

for (const width of WIDTHS) {
  test(`a time pill stays under the pointer that pressed it, and so do the rows below (${width} px)`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 })
    const writes = await openClosing(page, [null, null])
    const pills = page.getByRole('button', { name: 'Angeboten 1 h 30 min', exact: true })
    const [pressed, below] = [await box(pills.first()), await box(pills.last())]
    const press = () => page.mouse.click(pressed.x + pressed.width / 2, pressed.y + pressed.height / 2)

    await press()
    await expect(pills.first()).toHaveAttribute('aria-pressed', 'true')
    await expect(page.getByRole('button', { name: 'Wahl öffnen' })).toBeEnabled()
    await shot(page, `times-${width}`)
    expect(await box(pills.first())).toEqual(pressed)
    expect(await box(pills.last())).toEqual(below)

    // The same spot again: the choice made is pressed once more, which changes nothing.
    await press()
    await page.waitForTimeout(300)
    expect(writes).toEqual(['PUT pos-1 offered'])
  })

  test(`a time chosen instead of «Andere» stays under the pointer (${width} px)`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 })
    const writes = await openClosing(page, [chosen('typed', '105.00'), null])
    await expect(page.getByRole('button', { name: 'Andere: 1 h 45 min', exact: true })).toBeVisible()
    const pill = page.getByRole('button', { name: 'Angerechnet 45 min', exact: true })
    const pressed = await box(pill)
    const press = () => page.mouse.click(pressed.x + 10, pressed.y + pressed.height / 2)

    await press()
    await expect(pill).toHaveAttribute('aria-pressed', 'true')
    await expect(page.getByRole('button', { name: 'Andere: 1 h 45 min', exact: true })).toHaveCount(0)
    await expect(page.getByRole('button', { name: 'Wahl öffnen' })).toBeEnabled()
    await shot(page, `typed-${width}`)
    expect(await box(pill)).toEqual(pressed)

    await press()
    await page.waitForTimeout(300)
    expect(writes).toEqual(['PUT pos-1 counted replace'])
  })

  // KAN-1653: the refusal stood above the rows, so another one was under the pointer a moment later.
  test(`a refusal moves no row, and neither does dismissing it (${width} px)`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 })
    let refused = true
    const writes = await openClosing(page, [chosen('offered', '90.00'), null], undefined, [], () => refused)
    const pills = page.getByRole('button', { name: 'Angeboten 1 h 30 min', exact: true })
    const pill = page.getByRole('button', { name: 'Angerechnet 45 min', exact: true })
    const [pressed, below] = [await box(pill), await box(pills.last())]
    const press = () => page.mouse.click(pressed.x + pressed.width / 2, pressed.y + pressed.height / 2)

    await press()
    const alert = page.getByRole('main').getByRole('alert')
    await expect(alert).toBeVisible()
    await expect(pill).toBeEnabled()
    await shot(page, `refused-${width}`)
    expect([await box(pill), await box(pills.last())]).toEqual([pressed, below])
    expect((await box(alert)).y).toBeGreaterThan(below.y)

    refused = false
    await alert.getByRole('button', { name: 'Meldung schliessen' }).click()
    await expect(alert).toHaveCount(0)
    expect([await box(pill), await box(pills.last())]).toEqual([pressed, below])
    expect(writes).toEqual(['PUT pos-1 counted replace'])
  })

  test(`a typed time taken moves no row up under the press (${width} px)`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 })
    const writes = await openClosing(page, [null, null])
    await page.getByRole('button', { name: 'Andere', exact: true }).first().click()
    await page.getByRole('textbox', { name: 'Minuten' }).pressSequentially('50')
    const take = page.getByRole('button', { name: 'Übernehmen', exact: true })
    const below = page.getByRole('button', { name: 'Angeboten 1 h 30 min', exact: true }).last()
    const [pressed, next] = [await box(take), await box(below)]
    const press = () => page.mouse.click(pressed.x + pressed.width / 2, pressed.y + pressed.height / 2)

    await press()
    await expect(page.getByRole('button', { name: 'Andere: 50 min', exact: true })).toBeEnabled()
    await shot(page, `taken-${width}`)
    expect([await box(take), await box(below)]).toEqual([pressed, next])

    await press()
    await page.waitForTimeout(300)
    expect(writes).toEqual(['PUT pos-1 typed'])
  })

  test(`a warning that comes with the choice moves no row (${width} px)`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 })
    // Until a time is chosen the total counts the offered one, so this choice can pass the cost ceiling.
    const writes = await openClosing(page, [chosen('offered', '90.00'), null], (times) =>
      times[1].chosen?.choice === 'counted'
        ? [finding('above_cost_ceiling')]
        : [])
    const pill = page.getByRole('button', { name: 'Angerechnet 2 h 00 min', exact: true })
    const pressed = await box(pill)
    const press = () => page.mouse.click(pressed.x + pressed.width / 2, pressed.y + pressed.height / 2)

    await press()
    await expect(page.getByTestId('billing-warnings')).toBeVisible()
    await expect(pill).toBeEnabled()
    await shot(page, `warning-${width}`)
    expect(await box(pill)).toEqual(pressed)

    await press()
    await page.waitForTimeout(300)
    expect(writes).toEqual(['PUT pos-2 counted'])
  })
}

// The bullet of an open point stood inside the line: a point that wraps was wider than its box by the
// bullet and lost its line ends (as on «Leserechte»).
test('an open point that wraps can be read in full, on the page and in the question before «Rechnungsbereit»', async ({ page }) => {
  await page.setViewportSize({ width: 1024, height: 900 })
  const long = 'Bei einer gestoppten Gruppe ist noch nicht entschieden, ob die bereits geleisteten Arbeitsstunden dem Kunden verrechnet werden oder ob sie der Betrieb selbst übernimmt.'
  /** The lines a point takes, and how far it runs out of its box to the right. */
  const measured = (testId: string) =>
    page.getByTestId(testId).last().getByRole('listitem').evaluateAll((points) =>
      points.map((point) => {
        const [box, words] = [document.createRange(), document.createRange()]
        box.selectNodeContents(point)
        words.selectNodeContents(document.createTreeWalker(point, NodeFilter.SHOW_TEXT).nextNode()!)
        const over = box.getBoundingClientRect().right - point.getBoundingClientRect().right
        return { lines: words.getClientRects().length, over: Math.max(0, Math.round(over)) }
      }),
    )
  const stops = [finding('stopped_hours_not_decided')]
  await openClosing(page, [chosen('offered', '90.00'), chosen('offered', '90.00')], () => [finding('recipient_without_address')], stops)
  // A published text is as long as Nexotec writes it (Übersetzungen); the shipped ones fit this line.
  await page.route('**/v1/i18n/de', (route) =>
    route.fulfill({ json: { language: 'de', version: 1, values: { 'serviceOrderBilling.reasons.service_order_billing_stopped_hours_not_decided': long } } }))
  await page.reload()
  await expect(page.getByTestId('billing-stops').getByText(long)).toBeVisible()
  await shot(page, 'point')
  expect(await measured('billing-stops')).toEqual([{ lines: 2, over: 0 }])

  stops.pop()
  await page.reload()
  await page.getByRole('button', { name: 'Rechnungsbereit', exact: true }).click()
  await expect(page.getByRole('dialog').getByTestId('billing-warnings')).toBeVisible()
  await shot(page, 'question')
  expect(await measured('billing-warnings')).toEqual([{ lines: 2, over: 0 }])
})
