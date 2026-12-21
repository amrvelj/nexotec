import { expect } from '@playwright/test'
import { contact } from '../src/test/fixtures'
import { serveStaffSession, test } from './fixtures'

// KAN-947: Contact 360's «Fahrzeuge» row is a link to the car (FR-UI-05). The links inside its
// cells — the specification icon, the stock item, the merge marks, another party's name — must
// still win over that row link (§ The Data Grid: «a link inside a cell wins over the row click»).
// jsdom cannot tell which element paints on top; a real browser can: at each inner link's centre
// the topmost element is that link, not the row's `.dg-row-link`.

test.use({ viewport: { width: 1440, height: 900 } })

const vehicle = { id: 'v1', vin: 'WVWZZZ1JZXW000001', vehicleNumber: 'V-000001', make: 'Volkswagen', model: 'Golf', modelYear: 2021, trim: null }
const ROWS = [
  {
    id: 'p1', contactId: 'c1', vehicleId: 'v1', role: 'owner', effectiveFrom: '2025-03-01T00:00:00Z', effectiveTo: null,
    vehicle,
    otherParties: [{ contactId: 'c2', role: 'driver', displayName: 'Laura Muster' }],
    stockItem: { id: 's1', stockNumber: 'L-000001' },
    createdAt: '2025-03-01T00:00:00Z', updatedAt: '2025-03-01T00:00:00Z',
  },
  {
    id: 'p2', contactId: 'c1', vehicleId: 'v2', role: 'keeper', effectiveFrom: '2025-01-01T00:00:00Z', effectiveTo: '2025-02-01T00:00:00Z',
    vehicle: { ...vehicle, id: 'v2', vin: 'TMBJJ7NE5L0123456' },
    mergedIntoVehicleId: 'v3', mergedIntoVehicleVin: 'TMBJJ7NE5L0999999',
    otherParties: [], stockItem: null,
    createdAt: '2025-01-01T00:00:00Z', updatedAt: '2025-01-01T00:00:00Z',
  },
  {
    id: 'p3', contactId: 'c1', vehicleId: 'v4', role: 'driver', effectiveFrom: '2025-01-01T00:00:00Z', effectiveTo: '2025-02-01T00:00:00Z',
    vehicle: { ...vehicle, id: 'v4', vin: 'WAUZZZ8V0KA000004' },
    mergedIntoContactId: 'c9',
    otherParties: [], stockItem: null,
    createdAt: '2025-01-01T00:00:00Z', updatedAt: '2025-01-01T00:00:00Z',
  },
]

test('every link inside a Fahrzeuge row paints above the row link', async ({ page }) => {
  await serveStaffSession(page)
  await page.route('**/v1/contacts/c1', (route) => route.fulfill({ json: contact({ id: 'c1' }) }))
  await page.route('**/v1/contacts/c1/vehicles**', (route) => route.fulfill({ json: { items: ROWS } }))
  await page.goto('/contacts/c1?tab=vehicles')
  await expect(page.getByText('WAUZZZ8V0KA000004')).toBeVisible()

  const expected = ['/vehicles/v1?tab=specification', '/stock/s1', '/contacts/c2', '/vehicles/v3', '/contacts/c9']
  const hits = await page.evaluate((hrefs) => {
    return hrefs.map((href) => {
      const link = document.querySelector<HTMLAnchorElement>(`[role="row"] a:not(.dg-row-link)[href="${href}"]`)
      if (!link) return { href, top: 'missing' }
      // The grid scrolls sideways at this width: bring the link on screen before asking.
      link.scrollIntoView({ block: 'center', inline: 'center' })
      const box = link.getBoundingClientRect()
      const top = document.elementFromPoint(box.left + box.width / 2, box.top + box.height / 2)?.closest('a')
      // Identity, not the href: a vehicle-merge copy's row link names the same car as its badge.
      if (top === link) return { href, top: href }
      return { href, top: top ? `${top.className || 'a'} ${top.getAttribute('href')}` : 'none' }
    })
  }, expected)
  expect(hits).toEqual(expected.map((href) => ({ href, top: href })))
})
