import { expect } from '@playwright/test'
import type { ResourceList } from '../src/api/types'
import { ORDER_ID, order } from '../src/modules/aftersales/test/serviceOrderFixtures'
import { serveStaffSession, test } from './fixtures'

// KAN-1045: the date and time fields handed their value on only once they were left. Going straight
// from «Bis – Zeit» to the save button left the field on mouse down, the planner's warnings above
// the footer went away in that moment, the button moved up from under the pointer, and the browser
// sent no click: nothing was saved and nothing said so. Here, in a real browser (jsdom lays nothing
// out): the first press in the middle of the button sends the corrected time.

const RESOURCES = {
  items: [{ id: 'res-lift', kind: 'workplace', isActive: true, locationId: 'loc-1', locationLabel: 'Aarau', name: 'Lift 1', userId: null, userLabel: null }],
} as unknown as ResourceList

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
  const box = await dialog.getByRole('button', { name: /^(Einplanen|Trotzdem speichern)$/ }).boundingBox()
  if (box === null) throw new Error('the dialog has no save button on screen')
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2)
  await page.mouse.down()
  await page.mouse.up()

  await expect.poll(() => sent.length, 'the first press sends').toBe(2)
  expect(sent[1].endsAt).toContain('T16:00:00')
  await expect(dialog).toBeHidden()
})
