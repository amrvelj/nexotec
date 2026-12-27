import { expect, type Locator, type Page } from '@playwright/test'
import { serveStaffSession, test, type SessionOptions } from './fixtures'

// KAN-1724: a menu taller than the room beside its button lay partly outside the window — the row menu of
// «Lager» started 150 px above a 768 px window, and its first entries could be neither seen nor scrolled to.
// Every menu of the kit and the app now stays whole inside the window and scrolls when it has to
// (ui-kit `components/menuInWindow.ts`, through the theme). jsdom lays nothing out, so it is held here:
// the row menu at the ticket's 1366 × 650, the other menus each in a window lower than they are.
// `KAN1724_SHOTS=<dir>` writes the ticket's screenshots.

const NOW = '2026-12-27T09:00:00Z'

/** A car that was never bought: the longest row menu, with the most reasons beside its entries. */
function pipelineCar(i: number) {
  return {
    id: `s${i}`, stockNumber: `S-00000${i}`, vehicleLabel: `VW ID.${i} Pro Performance`, vin: `WVWZZZCDZMW12345${i}`, vehicleId: null,
    configurationId: null, condition: 'used', conditionChangeTargets: [], deleteBlockedBy: ['stock_item_delete_listed'], lifecycleStatus: 'pipeline',
    reservationState: 'none', ageingBucket: null, daysInStock: null, odometerKm: 10, listPrice: '42700.00', effectivePrice: '39900.00',
    basePrice: null, bodyStyle: 'SUV', exteriorColour: 'Mondsteingrau', firstRegistrationDate: null, inStockAt: null, leftStockAt: null,
    isInvoiceable: true, locationId: null, locationLabel: 'Thun', notionalInputTaxAmount: null, notionalInputTaxApplicable: false,
    notionalInputTaxOverridden: false, notionalInputTaxRate: null, orderDate: null, expectedDelivery: null, pipelineRef: null,
    purchaseDate: null, purchaseInvoiceRef: null, purchasePrice: null, supplierIsVatRegistered: true, supplierContactId: null,
    supplierLabel: null, valuationRefAmount: null, valuationRefId: null, valuationRefSource: null, valuationRefValuedAt: null, plate: null,
    costBasis: null, margin: null, marginPercent: null, createdAt: NOW, updatedAt: NOW, version: 1,
  }
}

/** «Lager» with six such cars, open and settled (its search box has taken the focus). */
async function openStock(page: Page, height: number, session: SessionOptions = {}) {
  await page.setViewportSize({ width: 1366, height })
  await serveStaffSession(page, {
    writableCapabilities: [
      'stock_items', 'stock_acquisition', 'stock_condition', 'stock_vin_correction', 'configurations', 'sales_contracts', 'sales_offers',
      'contacts', 'valuations', 'service_orders',
    ],
    ...session,
  })
  const items = [1, 2, 3, 4, 5, 6].map(pipelineCar)
  await page.route('**/v1/inventory/stock-items?**', (route) =>
    route.fulfill({ json: { items, nextCursor: null, total: items.length, totalIsEstimate: false } }),
  )
  await page.route('**/v1/inventory/stock-items/figures**', (route) =>
    route.fulfill({
      json: {
        vehicles: 6, stockValue: '0.00', prices: '239400.00', averageDaysInStock: null, overRedDays: 0, margin: null, marginPercent: null,
      },
    }),
  )
  await page.goto('/stock')
  await expect(page.getByText('S-000001')).toBeVisible()
  await expect(page.locator('[data-shortcut="search"]')).toBeFocused()
}

const rowMenuButton = (page: Page, row: number) =>
  page.locator('button[aria-haspopup="menu"]:has(svg.lucide-ellipsis)').nth(row - 1)

const pageLength = (page: Page) => page.evaluate(() => document.documentElement.scrollHeight)

/** What of the menu the user has in front of him: each entry that lies whole inside the menu's own box and the
 * window, and that the browser hits at its middle. */
async function entriesInSight(menu: Locator): Promise<string[]> {
  return menu.evaluate((el) => {
    const box = el.getBoundingClientRect()
    const [top, bottom] = [Math.max(box.top, 0), Math.min(box.bottom, window.innerHeight)]
    return Array.from(el.querySelectorAll<HTMLElement>('[data-menu-item]'))
      .filter((item) => {
        const r = item.getBoundingClientRect()
        if (r.top < top - 0.5 || r.bottom > bottom + 0.5) return false
        return item.contains(document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2))
      })
      .map((item) => item.innerText)
  })
}

async function allEntries(menu: Locator): Promise<string[]> {
  return menu.locator('[data-menu-item]').evaluateAll((items) => items.map((item) => (item as HTMLElement).innerText))
}

/** Opens the menu of `button`: it lies whole inside the window, does not make the page longer, and is lower than
 * its content (or this window would prove nothing). */
async function openLowMenu(page: Page, button: Locator): Promise<Locator> {
  const before = await pageLength(page)
  await button.click()
  const menu = page.getByRole('menu')
  await expect(menu).toBeVisible()
  await page.waitForTimeout(250) // its fade
  const seen = await menu.evaluate((el) => {
    const r = el.getBoundingClientRect()
    return { top: r.top, below: window.innerHeight - r.bottom }
  })
  expect(seen.top, 'px between the window’s top and the menu').toBeGreaterThanOrEqual(0)
  expect(seen.below, 'px between the menu and the window’s bottom').toBeGreaterThanOrEqual(0)
  expect((await pageLength(page)) - before, 'px the menu made the page longer').toBe(0)
  expect(await hidden(menu), 'px of the menu that scroll').toBeGreaterThan(0)
  return menu
}

/** How much of the menu does not show at once, in px. */
const hidden = (menu: Locator) => menu.evaluate((el) => el.scrollHeight - el.clientHeight)

/** Every entry, those that cannot be used and their reasons included, comes into sight with the wheel alone and
 * with the arrow keys alone. */
async function expectEveryEntryReached(page: Page, menu: Locator) {
  const all = await allEntries(menu)
  const box = (await menu.boundingBox())!
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2)
  const wheel = new Set(await entriesInSight(menu))
  for (let i = 0; i < 40; i++) {
    await page.mouse.wheel(0, 60)
    await page.waitForTimeout(30)
    for (const entry of await entriesInSight(menu)) wheel.add(entry)
  }
  expect(all.filter((entry) => !wheel.has(entry)), 'entries the mouse never reaches').toEqual([])
  await page.mouse.wheel(0, -4000)
  await page.waitForTimeout(100)

  // One round with ↓: from the first entry that can be used, past the last, back to the first.
  const usable = await menu.locator('[data-menu-item]:not([data-disabled])').count()
  const [focused, keys] = [new Set<string>(), new Set<string>()]
  for (let i = 0; i <= usable; i++) {
    await page.keyboard.press('ArrowDown')
    const current = await page.evaluate(() => (document.activeElement as HTMLElement).innerText)
    focused.add(current)
    const inSight = await entriesInSight(menu)
    expect(inSight, `the focused entry «${current}» is in sight`).toContain(current)
    for (const entry of inSight) keys.add(entry)
  }
  expect(focused.size, 'entries the arrow keys stop at').toBe(usable)
  expect(all.filter((entry) => !keys.has(entry)), 'entries never in sight with the arrow keys').toEqual([])
}

async function shot(page: Page, name: string) {
  if (process.env.KAN1724_SHOTS) await page.screenshot({ path: `${process.env.KAN1724_SHOTS}/${name}.png` })
}

for (const row of [1, 4, 6]) {
  test(`the row menu of a car never bought is whole in a 1366 × 650 window, on row ${row}`, async ({ page }) => {
    await openStock(page, 650)
    const menu = await openLowMenu(page, rowMenuButton(page, row))
    await expect(menu.getByRole('menuitem')).toHaveCount(12)
    if (row === 4) await shot(page, 'kan1724-row-menu-1366x650-top')
    await expectEveryEntryReached(page, menu)
    if (row === 4) {
      await page.keyboard.press('ArrowUp') // from the first entry that can be used to the last
      await shot(page, 'kan1724-row-menu-1366x650-end')
    }
  })
}

test('with room, the row menu keeps its own height and does not scroll', async ({ page }) => {
  await openStock(page, 1200)
  await rowMenuButton(page, 1).click()
  const menu = page.getByRole('menu')
  await expect(menu).toBeVisible()
  await page.waitForTimeout(250)
  expect(await hidden(menu)).toBe(0)
  expect(await entriesInSight(menu)).toEqual(await allEntries(menu))
})

test('the menu follows the window: it grows again when there is room', async ({ page }) => {
  await openStock(page, 500)
  const menu = await openLowMenu(page, rowMenuButton(page, 1))
  await page.setViewportSize({ width: 1366, height: 1200 })
  await expect.poll(() => hidden(menu)).toBe(0)
})

test('a press on the last entry that can be used runs it: the menu does not move under the mouse', async ({ page }) => {
  await openStock(page, 650)
  const menu = await openLowMenu(page, rowMenuButton(page, 4))
  const box = (await menu.boundingBox())!
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2)
  const last = menu.locator('[data-menu-item]:not([data-disabled])').last()
  // Down to where the last usable entry shows, the entries after it still hidden below.
  while (!(await entriesInSight(menu)).includes(await last.innerText())) {
    await page.mouse.wheel(0, 10)
    await page.waitForTimeout(30)
  }
  const [scrolled, entry] = [await menu.evaluate((el) => el.scrollTop), (await last.boundingBox())!]
  await page.mouse.move(entry.x + entry.width / 2, entry.y + entry.height / 2)
  await page.mouse.down()
  expect(await menu.evaluate((el) => el.scrollTop)).toBe(scrolled)
  await page.mouse.up()
  await expect(menu).toHaveCount(0)
})

test('«+ Neu» is whole in a window lower than it is', async ({ page }) => {
  await openStock(page, 260)
  const menu = await openLowMenu(page, page.getByRole('button', { name: 'Neu', exact: true }))
  await expectEveryEntryReached(page, menu)
})

test('«Eigener Bestand» is whole in a window lower than it is', async ({ page }) => {
  await openStock(page, 200)
  const menu = await openLowMenu(page, page.getByRole('button', { name: 'Eigener Bestand' }))
  await expectEveryEntryReached(page, menu)
})

test('the account menu of a user in many Betriebe is whole in a 1366 × 650 window', async ({ page }) => {
  const furtherMemberships = Array.from({ length: 16 }, (_, i) => ({
    id: `dealership-${i + 2}`, legalName: `Garage Muster ${i + 2} AG`, status: 'active' as const,
  }))
  await openStock(page, 650, { furtherMemberships })
  const menu = await openLowMenu(page, page.getByRole('button', { name: 'Kontomenü' }))
  await expectEveryEntryReached(page, menu)
  await shot(page, 'kan1724-account-menu-1366x650')
})

test('a group’s flyout beside the narrow sidebar is whole in a window lower than it is', async ({ page }) => {
  await openStock(page, 900)
  await page.getByRole('button', { name: 'Seitenleiste einklappen' }).click()
  await page.setViewportSize({ width: 1366, height: 180 })
  const menu = await openLowMenu(page, page.locator('[data-nav-group-icon="nexotec"]'))
  await expectEveryEntryReached(page, menu)
})

test('the technician’s menu is whole on a phone held on its side', async ({ page }) => {
  await serveStaffSession(page, { writableCapabilities: ['workshop_clock'] })
  await page.setViewportSize({ width: 667, height: 320 })
  await page.goto('/workshop/notifications')
  await page.waitForLoadState('networkidle')
  const menu = await openLowMenu(page, page.getByRole('button', { name: 'Menü', exact: true }))
  await expectEveryEntryReached(page, menu)
})
