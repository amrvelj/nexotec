import { expect } from '@playwright/test'
import { contact, contactAddress, contactPage } from '../src/test/fixtures'
import { serveStaffSession, test } from './fixtures'

// KAN-1235 (nightly staging test, 2026-12-19): at 1440 × 900, default columns and density, the
// contact list cut every name («Petra Zahler-…») and its place (FR-17's secondary) never showed:
// the locked name column had no width and took the kit's 120 px floor from its heading «Name».
// In a real browser, here: the double name is whole and the place stands beside it. (With the
// sidebar open the eight default columns then need 6 px more than the grid's 1150 px: the kit's
// 120 px floor of the other seven, unchanged here; the grid scrolls, its scrollbar drawn, KAN-1178.)

const ROWS = [
  contact({ id: 'c1', contactNumber: 'K-000001', firstName: 'Petra', lastName: 'Zahler-429922', address: contactAddress({ contactId: 'c1', addressLocality: 'Zürich' }) }),
  contact({ id: 'c2', contactNumber: 'K-000002', firstName: 'Laura', lastName: 'Muster', address: contactAddress({ id: 'address-2', contactId: 'c2', addressLocality: 'Bern' }) }),
]

test.use({ viewport: { width: 1440, height: 900 } })

test('the contact list shows a double name whole and its place in «Ort» at 1440 px', async ({ page }) => {
  await serveStaffSession(page)
  await page.route('**/v1/contacts?**', (route) => route.fulfill({ json: contactPage(ROWS) }))
  await page.goto('/contacts')
  const row = page.getByRole('row').filter({ hasText: 'K-000001' })
  // KAN-1206: the place is its own column, «Ort», beside the name.
  const name = row.getByRole('cell', { name: 'Petra Zahler-429922', exact: true }).getByText('Petra Zahler-429922', { exact: true })
  await expect(name).toBeVisible()
  // Whole: the text box is not narrower than what it holds.
  const cut = await name.evaluate((el) => el.scrollWidth > el.clientWidth)
  expect(cut, '«Petra Zahler-429922» is cut').toBe(false)
  await expect(row.getByText('Zürich')).toBeVisible()
  const place = await row.getByText('Zürich').evaluate((el) => el.scrollWidth > el.clientWidth)
  expect(place, 'the place is cut').toBe(false)
  if (process.env.KAN1235_SCREENSHOT) await page.screenshot({ path: process.env.KAN1235_SCREENSHOT })
})
