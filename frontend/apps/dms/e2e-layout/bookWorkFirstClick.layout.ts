import { expect, type Locator, type Page } from '@playwright/test'
import type { BookingRead, ClockAdded, PlannerDayRead, ResourceList, ServiceOrderRead, ValuationRead } from '../src/api/types'
import { ORDER_ID, order } from '../src/modules/aftersales/test/serviceOrderFixtures'
import { serveStaffSession, test } from './fixtures'

// KAN-1045: the date and time fields handed their value on only once they were left. Going straight
// from «Bis – Zeit» to the save button left the field on mouse down, the planner's warnings above
// the footer went away in that moment, the button moved up from under the pointer, and the browser
// sent no click: nothing was saved and nothing said so. Here, in a real browser (jsdom lays nothing
// out): the first press in the middle of the button sends the corrected time. And a date that is no
// day («30.02.2027»): its message came under the field in the same moment and pushed the button down
// from under the pointer; the first press brings the user back to the refused field.

const RESOURCES = {
  items: [{ id: 'res-lift', kind: 'workplace', isActive: true, locationId: 'loc-1', locationLabel: 'Aarau', name: 'Lift 1', userId: null, userLabel: null }],
} as unknown as ResourceList

const STAY: NonNullable<ServiceOrderRead['stay']> = {
  id: 'stay-1', arrivedAt: '2026-11-27T07:30:00Z', arrivedBy: 'user-1', arrivedByLabel: 'Sandra Keller', arrivalChannel: 'desk',
  arrivalMileage: 63100, previousMileage: 63000, mileageBelowPrevious: false, keyTag: null, parkingPlace: null, remark: null,
  departedAt: null, orders: [{ id: ORDER_ID, orderNumber: 'WA-2026-0406', state: 'accepted' }],
}

const WARNED = {
  error: {
    code: 'unprocessable_entity',
    message: 'warns',
    details: {
      reason: 'planning_warnings_unconfirmed',
      warnings: [{ code: 'after_pick_up', resourceId: null, againstBookingId: 'slot-2' }],
    },
  },
}

test.use({ viewport: { width: 1440, height: 900 } })

/** One press of the mouse in the middle of the button as it stands now, straight from the field. */
async function pressOnce(page: Page, button: Locator) {
  await button.scrollIntoViewIfNeeded()
  const box = await button.boundingBox()
  if (box === null) throw new Error('the button is not on screen')
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2)
  await page.mouse.down()
  await page.mouse.up()
}

test('«Einplanen»: a time corrected after a warning is sent by the first press on the button', async ({ page }) => {
  const sent: { endsAt: string }[] = []
  await serveStaffSession(page, { writableCapabilities: ['service_orders'] })
  await page.route(`**/v1/service-orders/${ORDER_ID}`, (route) => route.fulfill({ json: order() }))
  await page.route('**/v1/dealerships/*/planning/resources?**', (route) => route.fulfill({ json: RESOURCES }))
  await page.route('**/v1/service-orders/*/jobs/*/bookings', (route) => {
    sent.push(route.request().postDataJSON() as { endsAt: string })
    return sent.length === 1 ? route.fulfill({ status: 422, json: WARNED }) : route.fulfill({ json: order() })
  })

  await page.goto(`/aftersales/orders/${ORDER_ID}?tab=planning`)
  await page.getByRole('button', { name: 'Einplanen', exact: true }).click()
  const dialog = page.getByRole('dialog')
  await dialog.getByLabel('Von – Zeit').fill('08:00')
  await dialog.getByLabel('Bis – Zeit').fill('20:00')
  await dialog.getByRole('textbox', { name: 'Arbeitsplatz' }).click()
  await page.getByRole('option', { name: 'Lift 1' }).click()
  await dialog.getByRole('button', { name: 'Einplanen', exact: true }).click()
  await expect(dialog.getByRole('alert')).toBeVisible()
  expect(sent).toHaveLength(1)

  await dialog.getByLabel('Bis – Zeit').fill('16:00')
  // The footer's button, whichever of its two words it carries now.
  await pressOnce(page, dialog.getByRole('button', { name: /^(Einplanen|Trotzdem speichern)$/ }))

  await expect.poll(() => sent.length, 'the first press sends').toBe(2)
  expect(sent[1].endsAt).toContain('T16:00:00')
  await expect(dialog).toBeHidden()
})

test('«Buchung ändern»: an end corrected after «vor dem Beginn» is sent by the first press on «Speichern»', async ({ page }) => {
  const booking: BookingRead = {
    id: 'booking-1', kind: 'work', status: 'booked', startsAt: '2027-03-01T08:00:00Z', endsAt: '2027-03-01T09:30:00Z',
    resources: [{ resourceId: 'res-lift', kind: 'workplace', label: 'Lift 1' }],
    reference: { type: 'aftersales.order', id: ORDER_ID, label: 'WA-2026-0406' }, job: null, vehicle: null,
    note: null, blockReason: null, replan: null, overruledWarnings: [], version: 2,
  }
  const day: PlannerDayRead = {
    date: '2027-03-01', locationId: 'loc-1', startsAt: '2027-02-28T23:00:00Z', endsAt: '2027-03-01T23:00:00Z', gridMinutes: 15, people: [], bookings: [booking],
  }
  const sent: { endsAt: string }[] = []
  await serveStaffSession(page, { writableCapabilities: ['planner'] })
  await page.route('**/v1/dealerships/*/locations**', (route) => route.fulfill({ json: { items: [{ id: 'loc-1', name: 'Aarau', isActive: true }] } }))
  await page.route('**/v1/dealerships/*/planning/resources**', (route) => route.fulfill({ json: RESOURCES }))
  await page.route('**/v1/dealerships/*/planning/day**', (route) => route.fulfill({ json: day }))
  await page.route('**/v1/dealerships/*/planning/bookings/*', (route) => {
    sent.push(route.request().postDataJSON() as { endsAt: string })
    return route.fulfill({ json: { booking, markedForReplanning: [] } })
  })

  await page.goto('/planner?date=2027-03-01&location=loc-1')
  await page.getByRole('button', { name: /WA-2026-0406/ }).click()
  const dialog = page.getByRole('dialog')
  const save = dialog.getByRole('button', { name: 'Speichern', exact: true })
  await dialog.getByLabel('Bis – Zeit').fill('08:00')
  await pressOnce(page, save)
  await expect(dialog.getByRole('alert')).toBeVisible()
  expect(sent).toHaveLength(0)

  await dialog.getByLabel('Bis – Zeit').fill('11:00')
  await pressOnce(page, save)
  await expect.poll(() => sent.length, 'the first press sends').toBe(1)
  expect(sent[0].endsAt).toContain('T11:00:00')
  await expect(dialog).toBeHidden()
})

/** «Zeit nachtragen» on the order's section «Arbeit & Zeit»; what is sent is kept in `sent`. */
async function openAddTime(page: Page) {
  const sent: ClockAdded[] = []
  await serveStaffSession(page, { writableCapabilities: ['service_orders'] })
  await page.route(`**/v1/service-orders/${ORDER_ID}`, (route) => route.fulfill({ json: order({ stay: STAY, workshopStatus: 'in_work' }) }))
  await page.route('**/v1/contacts/advisor-options**', (route) => route.fulfill({ json: { items: [{ id: 'user-marco', label: 'Marco Gerber' }] } }))
  await page.route('**/v1/service-orders/*/clocks', (route) => {
    if (route.request().method() === 'GET') return route.fulfill({ json: [] })
    sent.push(route.request().postDataJSON() as ClockAdded)
    return route.fulfill({ json: {} })
  })
  await page.goto(`/aftersales/orders/${ORDER_ID}?tab=work`)
  await page.getByRole('button', { name: 'Zeit nachtragen', exact: true }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByLabel('Datum')).toBeVisible()
  return { dialog, sent, submit: dialog.getByRole('button', { name: 'Zeit nachtragen', exact: true }) }
}

test('«Zeit nachtragen»: a time typed last after «fehlt» is sent by the first press on the button', async ({ page }) => {
  const { dialog, sent, submit } = await openAddTime(page)
  await pressOnce(page, submit)
  expect(sent).toHaveLength(0)
  await dialog.getByRole('textbox', { name: 'Techniker' }).click()
  await page.getByRole('option', { name: 'Marco Gerber' }).click()
  await dialog.getByLabel('Grund').fill('Nicht gestempelt')
  await dialog.getByLabel('Von', { exact: false }).fill('08:00')
  await dialog.getByLabel('Bis', { exact: false }).fill('09:00')
  await pressOnce(page, submit)
  await expect.poll(() => sent.length, 'the first press sends').toBe(1)
})

test('«Zeit nachtragen»: a date that is no day brings the first press back to its field, with its message', async ({ page }) => {
  const { dialog, sent, submit } = await openAddTime(page)
  await dialog.getByLabel('Datum').fill('30.02.2027')
  await pressOnce(page, submit)
  await expect(dialog.getByText('Dieses Datum gibt es nicht', { exact: false })).toBeVisible()
  await expect(dialog.getByLabel('Datum')).toBeFocused()
  await expect(dialog.getByLabel('Datum')).toHaveValue('30.02.2027')
  expect(sent).toHaveLength(0)
})

test('«Bewertung erstellen»: a date that is no day brings the first press back to its field, with its message', async ({ page }) => {
  const replaced = {
    id: 'val-1', valuationNumber: 'BW-2026-0007', vehicleVin: 'WVWZZZ1KZAW574099', vehicleMake: 'VW', vehicleModel: 'Golf', vehicleTrim: null,
    vehiclePlate: null, vehicleFirstRegistration: '2021-04-01', mileage: 80000, contactId: null, contactLabel: null,
  } as ValuationRead
  await serveStaffSession(page, { writableCapabilities: ['valuations'] })
  await page.route('**/v1/valuations/val-1', (route) => route.fulfill({ json: replaced }))
  await page.route('**/v1/integrations/capabilities/valuation', (route) => route.fulfill({ json: { capabilityCode: 'valuation', granted: false } }))
  await page.goto('/valuations/new?supersedes=val-1')
  const dialog = page.getByRole('dialog')
  const date = dialog.getByLabel('Erstinverkehrsetzung')
  await date.fill('30.02.2027')
  await pressOnce(page, dialog.getByRole('button', { name: 'Erstellen', exact: true }))
  await expect(dialog.getByText('Dieses Datum gibt es nicht', { exact: false })).toBeVisible()
  await expect(date).toBeFocused()
})
