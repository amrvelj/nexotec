import { expect } from '@playwright/test'
import type { MyDayRead, WorkshopJobRead } from '../src/api/types'
import { serveStaffSession, test } from './fixtures'

// KAN-1702: «Fertig» refused after the technician went back to «Heute» is said there. The notice slot scrolls
// away with the page, so whoever had scrolled down his list never saw it; jsdom scrolls nothing. The words, the
// job named and the way back to it are the render test's. `KAN1702_SHOTS=<dir>` writes the ticket's screenshot.

const JOB = {
  jobId: 'job-0', jobName: 'Klimaservice', jobAdditionNumber: null, serviceOrderId: 'order-0', orderNumber: 'SA-2026-00020',
  orderState: 'accepted', vehicleId: 'car-0', vehicleLabel: 'ZH 120520 · Skoda Kodiaq', plate: 'ZH 120520', carHere: true,
  answerState: 'accepted', stopped: false,
} as const
const DAY: MyDayRead = {
  runningClock: null,
  jobs: Array.from({ length: 9 }, (_, i) => ({
    ...JOB, jobId: `job-${i}`, plate: `ZH ${120520 + i}`, vehicleLabel: `ZH ${120520 + i} · Skoda Kodiaq`, orderNumber: `SA-2026-0002${i}`,
    planned: [], myClockRunningSince: null, labourOpen: 1, labourDone: 0,
  })),
}
const OPENED: WorkshopJobRead = {
  ...JOB, orderVersion: 7, vehicleVin: 'TMBJJ7NS0K8000001', myClocks: [], myRunningClock: null, failedCheck: null,
  positions: [{
    id: 'pos-0', sortIndex: 1, kind: 'labour_time', state: 'open', text: 'Klimaanlage prüfen',
    time: { quantity: '1.5', unit: 'hours', workUnitsPerHour: null, hours: '1.50' }, checkNeeded: false, doneAt: null,
    doneByLabel: null, clockedNow: [], clockedMinutes: '113.00', countedMinutes: '107.00',
  }],
}

test('a refusal that arrives on «Heute» is in sight, however far down the list is scrolled', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await serveStaffSession(page, { writableCapabilities: ['workshop_clock'] })
  await page.route('**/v1/technician/today', (route) => route.fulfill({ json: DAY }))
  await page.route('**/v1/technician/jobs/*', (route) => route.fulfill({ json: OPENED }))
  let refuse = () => {}
  const refused = new Promise<void>((resolve) => (refuse = resolve))
  await page.route('**/v1/technician/positions/*/done', async (route) => {
    await refused
    await route.fulfill({ status: 409, json: { error: { code: 'conflict', message: 'x', details: { reason: 'service_order_frozen' } } } })
  })

  await page.goto(`/workshop/jobs/${JOB.jobId}`)
  await page.getByRole('button', { name: 'Fertig' }).click()
  await page.getByRole('button', { name: 'Zurück' }).click()
  await expect(page.getByTestId('workshop-job-card')).toHaveCount(9)
  await page.getByTestId('workshop-job-card').last().scrollIntoViewIfNeeded()
  expect(await page.evaluate(() => window.scrollY)).toBeGreaterThan(200)

  refuse()
  const alert = page.getByTestId('workshop-refused')
  await expect(alert).toBeVisible()
  await expect(alert).toBeInViewport({ ratio: 1 })
  // Right below the header, which stays too, and across the phone.
  const header = (await page.locator('header').boundingBox())!
  const box = (await alert.boundingBox())!
  expect(Math.abs(box.y - (header.y + header.height))).toBeLessThan(1)
  expect(box.width).toBeGreaterThan(385)
  // What scrolls behind it does not show through its words.
  expect(await alert.evaluate((el) => getComputedStyle(el).backgroundColor)).toMatch(/^rgb\(/)
  if (process.env.KAN1702_SHOTS) await page.screenshot({ path: `${process.env.KAN1702_SHOTS}/kan1702-refused-on-heute-390.png` })
  await alert.getByRole('button', { name: 'Gruppe öffnen' }).click()
  await expect(page.getByRole('heading', { level: 1, name: 'ZH 120520 · Klimaservice' })).toBeVisible()
  if (process.env.KAN1702_SHOTS) await page.screenshot({ path: `${process.env.KAN1702_SHOTS}/kan1702-refused-on-its-job-390.png` })
})
