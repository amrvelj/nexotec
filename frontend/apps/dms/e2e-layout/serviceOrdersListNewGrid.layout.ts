import { expect, type Page } from '@playwright/test'
import { summary } from '../src/modules/aftersales/test/serviceOrderFixtures'
import { readFileSync } from 'node:fs'
import { serveStaffSession, test } from './fixtures'
import { notInFull } from './inFull'

// KAN-1207 (UIR-04): the workshop orders on the toolbar line in a real browser — «Alle» and the six
// queues as one line of tabs with counts (the columns are the render test's). `KAN1207_SHOTS=<dir>` also
// writes the ticket's screenshots (exit criterion: a screenshot of each list).

const ORDERS: [string, string, string, string, string | null, string][] = [
  ['WA-2026-0412', 'accepted', 'Mercedes-Benz GLC · W1KBMRB80MN6DTN3X', 'Reto Wyss', 'not_planned', 'Aarau'],
  ['WA-2026-0411', 'accepted', 'VW Golf · WVWZZZ1KZBW000111', 'Laura Muster', 'in_work', 'Aarau'],
  ['WA-2026-0409', 'draft', 'Skoda Octavia · TMBJJ7NE5L0000222', 'Garage Gerber AG', 'car_here', 'Baden'],
  ['WA-2026-0408', 'ready_for_billing', 'Audi A3 · WAUZZZ8V5KA000333', 'Marco Bernasconi', 'work_done', 'Aarau'],
  ['WA-2026-0405', 'cancelled', 'Toyota Yaris · VNKKG3D3X0A000444', 'Sophie Favre', null, 'Baden'],
]

const ROWS = ORDERS.map(([orderNumber, state, vehicleLabel, contactLabel, workshopStatus, locationLabel], i) =>
  summary({
    id: `order-${i}`, orderNumber, state: state as never, vehicleLabel, workshopStatus: workshopStatus as never, locationLabel,
    contact: { contactId: `c-${i}`, label: contactLabel }, invoiceRecipient: { contactId: `c-${i}`, label: contactLabel },
    orderDate: `2026-12-${20 - i}`, createdAt: `2026-12-${20 - i}T08:10:00Z`,
  }),
)

const QUEUE: Record<string, (i: number) => boolean> = {
  arriving_today: (i) => i === 0,
  pick_up_today: (i) => i === 3,
  in_workshop: (i) => i === 1 || i === 3,
  waiting_for_answer: (i) => i === 2,
  ready_for_billing: (i) => i === 3,
  unassigned: () => false,
}

async function serveOrders(page: Page) {
  await serveStaffSession(page)
  await page.route('**/v1/service-orders?**', (route) => {
    const params = new URL(route.request().url()).searchParams
    const chip = params.get('chip')
    const items = ROWS.filter((_, i) => !chip || QUEUE[chip](i))
    return route.fulfill({
      json: { items: params.get('limit') === '1' ? [] : items, nextCursor: null, total: items.length, totalIsEstimate: false },
    })
  })
}

async function shot(page: Page, name: string) {
  if (process.env.KAN1207_SHOTS) await page.screenshot({ path: `${process.env.KAN1207_SHOTS}/${name}.png` })
}

test('«Alle» and the six queues are one line of tabs with counts', async ({ page }) => {
  await page.setViewportSize({ width: 1600, height: 900 })
  await serveOrders(page)
  await page.goto('/aftersales')
  await expect(page.getByText('WA-2026-0412')).toBeVisible()
  const tabs = [['Alle', 5], ['Heute erwartet', 1], ['Abholung heute', 1], ['In der Werkstatt', 2], ['Wartet auf Antwort', 1], ['Rechnungsbereit', 1], ['Ohne Berater', 0]] as const
  for (const [name, count] of tabs) {
    await expect(page.getByRole('button', { name: new RegExp(`^${name}, ${count}`) })).toBeVisible()
  }
  const tops = await Promise.all(
    ['Alle', 'Ohne Berater'].map(async (name) => (await page.getByRole('button', { name: new RegExp(`^${name},`) }).boundingBox())!.y),
  )
  expect(Math.abs(tops[0] - tops[1])).toBeLessThan(2)
  await shot(page, 'kan1207-service-orders-list-1600')
})

test('at 1920 px the search sits on the tabs\' line', async ({ page }) => {
  await page.setViewportSize({ width: 1920, height: 900 })
  await serveOrders(page)
  await page.goto('/aftersales')
  await expect(page.getByText('WA-2026-0412')).toBeVisible()
  const tab = (await page.getByRole('button', { name: /^Alle,/ }).boundingBox())!
  const search = (await page.getByPlaceholder(/Auftragsnummer/).boundingBox())!
  // One line: the search's box overlaps the tab's row (at 1600 px seven tabs push it to a second line).
  expect(search.y).toBeLessThan(tab.y + tab.height)
  await shot(page, 'kan1207-service-orders-list-1920')
})

test('a tab and a heading filter (screenshot)', async ({ page }) => {
  await page.setViewportSize({ width: 1600, height: 900 })
  await serveOrders(page)
  await page.goto('/aftersales')
  await expect(page.getByText('WA-2026-0412')).toBeVisible()
  await page.getByRole('button', { name: /^In der Werkstatt,/ }).click()
  await expect(page.getByRole('row').filter({ hasText: 'WA-2026-0412' })).toHaveCount(0)
  await page.getByRole('button', { name: 'Filtern, sortieren, ausblenden: Auftragsstatus' }).click()
  await expect(page.getByRole('dialog')).toBeVisible()
  await page.waitForTimeout(300)
  await shot(page, 'kan1207-service-orders-list-state-filter-1600')
})

// KAN-1651: the customer read «Peter …» at 1440 px and the workshop status «Nicht eingepl…» at 1024 px. Cars as
// an order names them (plate, brand and model; a VIN before the plate is known) and customers of ordinary length.
const STATUSES = ['not_planned', 'planned', 'car_here', 'in_work', 'work_done', 'checked', 'ready_for_pickup', 'handed_over'] as const
const CARS_AND_CUSTOMERS: [string, string][] = [
  ['ZH 348 117 · Mercedes-Benz GLC', 'Sandra Zimmermann'],
  ['AG 120 521 · Volkswagen Golf', 'Alexandra Baumgartner'],
  ['WAUZZZ8V5KA000333', 'Marco Bernasconi'],
  ['TI 206 418 · Volkswagen Transporter', 'Garage Gerber AG'],
  ['BE 52 341 · Skoda Octavia Combi', 'Christoph Hofstetter'],
  ['BL 9 911 · Toyota Yaris', 'Laura Muster'],
  ['LU 34 008 · Cupra Formentor', 'Marie-Christine Favre'],
  ['ZH 862 002 · Volkswagen Golf', 'Anna Keller'],
]
const WHOLE_ROWS = CARS_AND_CUSTOMERS.map(([vehicleLabel, contactLabel], i) =>
  summary({
    id: `whole-${i}`, orderNumber: `SA-2026-0004${i}`, state: i === 6 ? 'cancelled' : 'accepted', carStillHere: i === 6, vehicleLabel,
    workshopStatus: STATUSES[i], locationLabel: 'Hauptsitz Zürich', qualityCheckFailed: i === 4, vinMissing: i === 5,
    contact: { contactId: `w-${i}`, label: contactLabel }, invoiceRecipient: { contactId: `w-${i}`, label: contactLabel },
    orderDate: '2026-08-08', createdAt: '2026-08-08T08:10:00Z',
  }),
)

for (const language of ['de', 'fr', 'it', 'en'] as const) {
  const words = (file: string) =>
    JSON.parse(readFileSync(new URL(`../src/i18n/locales/${language}/${file}.json`, import.meta.url), 'utf8')) as Record<string, Record<string, string>>
  const status = words('serviceOrder').workshopStatus
  const heading = words('serviceOrders').columns

  test(`the customer and every workshop status are read in full at 1024, 1440 and 1920 px (${language})`, async ({ page }) => {
    await serveOrders(page)
    await page.route('**/v1/me/preferences/ui', (route) =>
      route.fulfill({ json: { payload: { schemaVersion: 1, sidebarCollapsed: false, uiLanguage: language, density: 'default' } } }),
    )
    await page.route('**/v1/service-orders?**', (route) => {
      const counted = new URL(route.request().url()).searchParams.get('limit') === '1'
      return route.fulfill({ json: { items: counted ? [] : WHOLE_ROWS, nextCursor: null, total: 8, totalIsEstimate: false } })
    })
    const shown = [...STATUSES.map((s) => status[s]), ...CARS_AND_CUSTOMERS.flat()]
    // The number, the car with its customer and the workshop status always; the others by rank, whole or not at all.
    const drawn: [number, string[]][] = [
      [1024, ['orderNumber', 'vehicleAndContact', 'workshopStatus']],
      [1440, ['orderNumber', 'vehicleAndContact', 'state', 'workshopStatus']],
      [1920, ['orderNumber', 'vehicleAndContact', 'state', 'workshopStatus', 'qualityCheckFailed', 'vinMissing']],
    ]
    for (const [width, ids] of drawn) {
      await page.setViewportSize({ width, height: 800 })
      await page.goto('/aftersales')
      await expect(page.getByText('SA-2026-00040')).toBeVisible()
      await page.evaluate(() => document.fonts.ready)
      expect(await notInFull(page, shown), `${width} px`).toEqual([])
      const headings = page.getByRole('columnheader').filter({ hasText: /\S/ })
      await expect(headings).toHaveText(ids.map((id) => new RegExp(`^${heading[id]}`)))
      // Nothing stands half under the row menu: a column that does not fit is not drawn.
      const beyond = await page.getByRole('table').evaluate((table) => table.getBoundingClientRect().width - table.parentElement!.clientWidth)
      expect(beyond, `${width} px`).toBeLessThanOrEqual(0)
      if (process.env.KAN1651_SHOTS) await page.screenshot({ path: `${process.env.KAN1651_SHOTS}/kan1651-service-orders-${language}-${width}.png` })
    }
  })
}

test('a column the width leaves out is one tick away in «Ansicht» (KAN-1651)', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  await serveOrders(page)
  await page.goto('/aftersales')
  await expect(page.getByText('WA-2026-0412')).toBeVisible()
  const location = page.getByRole('columnheader', { name: /^Standort/ })
  await expect(location).toHaveCount(0)
  await page.getByRole('button', { name: 'Ansicht', exact: true }).click()
  const tick = page.getByRole('checkbox', { name: /^Standort/ })
  await expect(tick).not.toBeChecked()
  await tick.click()
  await expect(location).toHaveCount(1)
})
