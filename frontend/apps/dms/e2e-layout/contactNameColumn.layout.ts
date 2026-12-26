import { expect } from '@playwright/test'
import { contact, contactAddress, contactPage } from '../src/test/fixtures'
import { serveStaffSession, test } from './fixtures'

// KAN-1235 (nightly staging test, 2026-12-19): at 1440 × 900 the contact list cut every name
// («Petra Zahler-…»). KAN-1206 then gave the place its own column, «Ort», last of Anto's seven default
// columns; with the sidebar open these need about 143 px more than the grid has, so the list scrolls
// sideways and «Ort» lay out of view. KAN-1237 (Anto, 25.12.2026): the seven keep their widths and
// «Ort» stands before «E-Mail», so what lies at the edge is the e-mail address. In a real browser,
// here: without scrolling, the name is whole and all of «Ort» is left of the fixed row menu.

const ROWS = [
  contact({ id: 'c1', contactNumber: 'K-000001', firstName: 'Petra', lastName: 'Zahler-429922', address: contactAddress({ contactId: 'c1', addressLocality: 'Zürich' }) }),
  contact({ id: 'c2', contactNumber: 'K-000002', firstName: 'Laura', lastName: 'Muster', address: contactAddress({ id: 'address-2', contactId: 'c2', addressLocality: 'Bern' }) }),
]

test.use({ viewport: { width: 1440, height: 900 } })

test('the contact list shows a double name and its place in «Ort» whole at 1440 px, without scrolling', async ({ page }) => {
  await serveStaffSession(page)
  await page.route('**/v1/contacts?**', (route) => route.fulfill({ json: contactPage(ROWS) }))
  await page.goto('/contacts')
  const row = page.getByRole('row').filter({ hasText: 'K-000001' })
  const name = row.getByRole('cell', { name: 'Petra Zahler-429922', exact: true }).getByText('Petra Zahler-429922', { exact: true })
  await expect(name).toBeVisible()
  // Whole: the text box is not narrower than what it holds.
  const cut = await name.evaluate((el) => el.scrollWidth > el.clientWidth)
  expect(cut, '«Petra Zahler-429922» is cut').toBe(false)
  const place = await row.getByText('Zürich').evaluate((el) => el.scrollWidth > el.clientWidth)
  expect(place, 'the place is cut').toBe(false)

  // In view: `toBeVisible` passes for a cell scrolled out of the grid, so its place is measured
  // against the fixed columns that would cover it (KAN-1237).
  await expect(page.getByRole('button', { name: 'Seitenleiste einklappen' }), 'the sidebar is open').toBeVisible()
  const ort = [
    ['the heading «Ort»', page.getByRole('columnheader', { name: 'Ort', exact: true })],
    ['the place', row.getByRole('cell', { name: 'Zürich', exact: true })],
  ] as const
  for (const [what, cell] of ort) {
    const at = await cell.evaluate((el) => {
      const line = el.closest('[role="row"]') as HTMLElement
      const edge = (side: 'left' | 'right') => (line.querySelector(`[data-pinned-edge="${side}"]`) as HTMLElement).getBoundingClientRect()
      const { left, right } = el.getBoundingClientRect()
      return { left, right, fixedLeft: edge('left').right, rowMenu: edge('right').left }
    })
    expect(at.left, `${what} is under the fixed first columns`).toBeGreaterThanOrEqual(at.fixedLeft)
    expect(at.right, `${what} is under the fixed row menu`).toBeLessThanOrEqual(at.rowMenu)
  }
  if (process.env.KAN1235_SCREENSHOT) await page.screenshot({ path: process.env.KAN1235_SCREENSHOT })
})
