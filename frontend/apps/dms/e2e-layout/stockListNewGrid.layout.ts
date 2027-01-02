import { expect, type Page } from '@playwright/test'
import { serveStaffSession, test } from './fixtures'
import { notInFull } from './inFull'

// KAN-1205 (UIR-02): the stock list on the new grid in a real browser. jsdom lays nothing out, so
// whether the columns the list shows by itself (Marge since KAN-1322, Karosserie, Listenpreis,
// Einkaufsdatum, Einkaufspreis, Kontrollschild; Anto, 22.12.2026) leave a normal window and join a wide one is
// proved here. `KAN1205_SHOTS=<dir>` also writes the ticket's screenshots (exit criterion 5).

const NOW = '2026-12-22T09:00:00Z'
const CARS: [string, string, string, number, string | null, string | null, string, number | null, string][] = [
  ['S-000006', 'VW Golf VIII 1.5 eTSI Style DSG', 'used', 42300, '27900.00', 'Delfingrau Metallic', 'in_stock', 12, 'Limousine'],
  ['S-000007', 'Audi A4 Avant 40 TDI quattro', 'used', 61000, '31900.00', 'Mythosschwarz', 'in_stock', 133, 'Kombi'],
  ['S-000008', 'Škoda Octavia Combi RS 2.0 TSI', 'used', 38200, null, 'Race-Blau', 'in_stock', 64, 'Kombi'],
  ['S-000009', 'Cupra Formentor VZ 2.0 TSI 4Drive', 'demo', 8900, '45900.00', 'Graphene Grey', 'in_stock', 21, 'SUV'],
  ['S-000010', 'VW ID.4 Pro Performance', 'new', 10, '49990.00', 'Mondsteingrau', 'pipeline', null, 'SUV'],
  ['S-000011', 'Seat Leon ST FR 1.5 eTSI', 'tagesz', 120, '33500.00', 'Desire Red', 'in_stock', 151, 'Kombi'],
]

function row([stockNumber, vehicleLabel, condition, km, price, colour, lifecycle, days, body]: (typeof CARS)[number], i: number) {
  return {
    id: `s${i}`, stockNumber, vehicleLabel, vin: `WVWZZZCDZMW12345${i}`, vehicleId: null, condition, conditionChangeTargets: [],
    lifecycleStatus: lifecycle, reservationState: i === 1 ? 'reserved' : 'none',
    ageingBucket: days === null ? null : days > 120 ? 'red' : days > 60 ? 'amber' : 'green', daysInStock: days, odometerKm: km,
    listPrice: '42700.00', effectivePrice: price, basePrice: null, bodyStyle: body, exteriorColour: colour,
    firstRegistrationDate: lifecycle === 'pipeline' ? null : '2021-03-15', inStockAt: NOW, leftStockAt: null, isInvoiceable: true,
    locationId: null, locationLabel: i % 2 ? 'Bern' : 'Thun', notionalInputTaxAmount: null, notionalInputTaxApplicable: false,
    notionalInputTaxOverridden: false, notionalInputTaxRate: null, orderDate: null, expectedDelivery: null, pipelineRef: null,
    purchaseDate: lifecycle === 'pipeline' ? null : '2026-12-01', purchaseInvoiceRef: null,
    purchasePrice: lifecycle === 'pipeline' ? null : '21500.00', supplierIsVatRegistered: true, supplierContactId: null,
    supplierLabel: 'Test Lieferant AG', valuationRefAmount: null, valuationRefId: null, valuationRefSource: null,
    valuationRefValuedAt: null, plate: lifecycle === 'pipeline' ? null : `ZH 12052${i}`, createdAt: NOW, updatedAt: NOW, version: 1,
  }
}
// KAN-1322: the server's margin per car (none for the car without a price or not yet bought).
const MARGINS = ['4309.07', '-512.40', null, '12960.12', null, '6129.33']
const ROWS = CARS.map(row).map((r, i) => ({
  ...r, costBasis: r.purchasePrice, margin: MARGINS[i], marginPercent: MARGINS[i] === null ? null : '16.7',
}))

async function serveStock(page: Page, rows = ROWS) {
  await serveStaffSession(page)
  await page.route('**/v1/inventory/stock-items?**', (route) => {
    const params = new URL(route.request().url()).searchParams
    const filters = params.getAll('filter')
    const items = rows.filter((r) =>
      filters.every((f) =>
        f === 'lifecycleStatus:isNot:pipeline' ? r.lifecycleStatus !== 'pipeline'
          : f === 'effectivePrice:greaterThan:0' ? r.effectivePrice !== null && Number(r.effectivePrice) > 0
          : f === 'effectivePrice:isEmpty' ? r.effectivePrice === null
            : f === 'purchaseDate:isEmpty' ? r.purchaseDate === null
              : f === 'daysInStock:atLeast:121' ? (r.daysInStock ?? 0) >= 121
                : true,
      ),
    )
    return route.fulfill({ json: { items: params.get('limit') === '1' ? [] : items, nextCursor: null, total: items.length, totalIsEstimate: false } })
  })
  await page.route('**/v1/inventory/stock-items/figures**', (route) =>
    route.fulfill({
      json: {
        vehicles: 6, stockValue: '107500.00', prices: '189190.00', averageDaysInStock: 76, overRedDays: 2, margin: '22886.12',
        marginPercent: '13.9',
      },
    }),
  )
}

const AUTOMATIC = ['Marge', 'Karosserie', 'Listenpreis', 'Einkaufsdatum', 'Einkaufspreis', 'Kontrollschild']
async function automaticShown(page: Page): Promise<string[]> {
  const headings = await page.getByRole('columnheader').allTextContents()
  return AUTOMATIC.filter((label) => headings.some((h) => h.trim().startsWith(label)))
}

/** Every heading and cell of the grid whose content does not fit its box, by its text. A cell
 * clips (`overflow: hidden`), so its text is wider than it; a heading paints over its neighbour
 * (`overflow: visible`), so its label and sort sign are measured against its own edges. */
async function cut(page: Page): Promise<string[]> {
  return page.evaluate(() => {
    const out: string[] = []
    for (const box of Array.from(document.querySelectorAll<HTMLElement>('[role="columnheader"], [role="cell"]'))) {
      const text = (box.textContent ?? '').trim()
      // A cell without text (the row menu's, the selection's) holds no value to cut.
      if (!text) continue
      const inner = Array.from(box.querySelectorAll<HTMLElement>('*')).concat(box)
      let overflows = inner.some((e) => e.scrollWidth > e.clientWidth + 1 && getComputedStyle(e).overflow !== 'visible')
      if (box.getAttribute('role') === 'columnheader') {
        const edge = box.getBoundingClientRect()
        overflows ||= inner
          .filter((e) => e !== box && getComputedStyle(e).position !== 'absolute' && e.getBoundingClientRect().width > 0)
          .some((e) => {
            const r = e.getBoundingClientRect()
            return r.right > edge.right + 0.5 || r.left < edge.left - 0.5
          })
      }
      if (overflows) out.push(text.slice(0, 40))
    }
    return out
  })
}

/** Anto, 22.12.2026 («Whole values, small scroll»): no heading or value is cut; the car's name
 * (with the VIN after it) is the one column that may end in «…». */
async function cutValues(page: Page): Promise<string[]> {
  return (await cut(page)).filter((text) => !CARS.some(([, label]) => text.startsWith(label)))
}

async function shot(page: Page, name: string) {
  if (process.env.KAN1205_SHOTS) await page.screenshot({ path: `${process.env.KAN1205_SHOTS}/${name}.png` })
}

test('at a normal window the automatic columns stay out; Anto’s default set and the key figures show', async ({ page }) => {
  await page.setViewportSize({ width: 1600, height: 900 })
  await serveStock(page)
  await page.goto('/stock')
  await expect(page.getByText('S-000006')).toBeVisible()
  await expect(page.getByRole('group', { name: 'Kennzahlen' })).toContainText('Fahrzeuge 6')
  expect(await automaticShown(page)).toEqual([])
  await expect(page.getByRole('columnheader', { name: /^Standtage/ })).toBeVisible()
  expect(await cutValues(page)).toEqual([])
  await shot(page, 'kan1205-stock-list-1600')
})

// KAN-1833: the widths were measured in German on a machine with the font Inter. In the other languages a
// heading is longer («Giorni a magazzino»), and most machines draw another font: a heading stays whole in both.
for (const language of ['de', 'fr', 'it', 'en'] as const) {
  test(`no heading and no value is cut in ${language}, the automatic columns in`, async ({ page }) => {
    await page.setViewportSize({ width: 3800, height: 900 })
    // The longest status there is: «Storno ausstehend», «Annulation en cours».
    await serveStock(page, ROWS.map((r, i) => (i === 0 ? { ...r, lifecycleStatus: 'storno_pending' } : r)))
    await page.route('**/v1/me/preferences/ui', (route) => route.fulfill({ json: { payload: { uiLanguage: language } } }))
    await page.goto('/stock')
    await expect(page.locator('html')).toHaveAttribute('lang', new RegExp(`^${language}`))
    await expect(page.getByText('S-000006')).toBeVisible()
    await expect.poll(() => page.getByRole('columnheader').count()).toBe(21) // every automatic column has joined
    expect(await cutValues(page)).toEqual([])
    await shot(page, `kan1833-stock-list-${language}`)
  })
}

// KAN-1321 put «Treibstoff», «Getriebe» and «PS» (388 px) in the default set: the wide windows grew by as much.
test('at a wide window the automatic columns join, in Anto’s order', async ({ page }) => {
  await page.setViewportSize({ width: 3200, height: 900 })
  await serveStock(page)
  await page.goto('/stock')
  await expect(page.getByText('S-000006')).toBeVisible()
  await expect.poll(() => automaticShown(page)).toEqual(AUTOMATIC)
  await page.setViewportSize({ width: 2800, height: 900 })
  await expect.poll(async () => (await automaticShown(page)).length).toBeGreaterThan(0)
  expect(await cutValues(page)).toEqual([])
  await shot(page, 'kan1205-stock-list-2800')
})

test('KAN-1322: «Marge» joins first, its sum and percent in the key figures and the totals row', async ({ page }) => {
  await page.setViewportSize({ width: 2800, height: 900 })
  await serveStock(page)
  await page.goto('/stock')
  await expect(page.getByText('S-000006')).toBeVisible()
  await expect.poll(async () => (await automaticShown(page))[0]).toBe('Marge')
  await expect(page.getByRole('group', { name: 'Kennzahlen' })).toContainText("Marge CHF 22'886.12 · 13.9 %")
  // A loss, as every CHF amount shows one: «− CHF 512.40».
  await expect(page.getByRole('cell', { name: '− CHF 512.40', exact: true })).toBeVisible()
  expect(await cutValues(page)).toEqual([])
  await shot(page, 'kan1322-stock-list-marge-2800')
})

test('«Kundenansicht» and the key figures folded (screenshots)', async ({ page }) => {
  await page.setViewportSize({ width: 1600, height: 900 })
  await serveStock(page)
  await page.goto('/stock')
  await expect(page.getByText('S-000006')).toBeVisible()
  await page.getByRole('button', { name: 'Ansicht', exact: true }).click()
  await page.getByRole('switch', { name: /Kennzahlen/ }).click()
  await page.keyboard.press('Escape')
  await expect(page.getByRole('group', { name: 'Kennzahlen' })).toHaveCount(0)
  // The menu has closed (its fade included) before the screenshot.
  await expect(page.getByRole('switch', { name: /Kennzahlen/ })).toBeHidden()
  await page.waitForTimeout(400)
  await shot(page, 'kan1205-stock-list-figures-folded-1600')

  await page.getByRole('button', { name: 'Kundenansicht', exact: true }).click()
  await expect(page.getByText('Kundenansicht: Die Liste zeigt nur Fahrzeuge im Verkauf')).toBeVisible()
  // KAN-1363 (Anto, option C): the ordered car with a price is listed, a car without a price is not.
  await expect(page.getByText('S-000010')).toBeVisible()
  await expect(page.getByText('auf Anfrage')).toHaveCount(0)
  for (const row of ROWS.filter((r) => r.effectivePrice === null)) await expect(page.getByText(row.stockNumber, { exact: true })).toHaveCount(0)
  expect(await cutValues(page)).toEqual([])
  await shot(page, 'kan1205-stock-list-kundenansicht-1600')
})

// KAN-1207 (the last UIR-04 PR; KAN-454): a CHF bound of the one filter editor keeps a half-typed amount — «0.» stays
// «CHF 0.» while it is typed, then «CHF 0.5» — where it emptied before (the bound was held as a number only).
// `KAN1207_SHOTS=<dir>` writes the ticket's screenshot.
test('a CHF bound in the filter editor keeps a half-typed amount', async ({ page }) => {
  await page.setViewportSize({ width: 1600, height: 900 })
  await serveStock(page)
  await page.goto('/stock')
  await expect(page.getByText('S-000006')).toBeVisible()
  await page.getByRole('button', { name: 'Filtern, sortieren, ausblenden: Effektivpreis' }).click()
  const editor = page.getByRole('dialog')
  const low = editor.getByRole('textbox', { name: 'mindestens' })
  await low.pressSequentially('0.')
  await expect(low).toHaveValue('CHF 0.')
  await low.pressSequentially('5')
  await expect(low).toHaveValue('CHF 0.5')
  await expect(low).toBeFocused()
  await page.waitForTimeout(300)
  if (process.env.KAN1207_SHOTS) await page.screenshot({ path: `${process.env.KAN1207_SHOTS}/kan1207-chf-bound-1600.png` })
})

// KAN-1692: a day bound's calendar opens inside «Filter»'s popover, at the right edge of the window, and
// lies whole in the window and above the panel; a pick applies the bound, the panel staying open; a text that
// is no day is said below both bounds, across the panel. jsdom lays nothing out. `KAN1692_SHOTS=<dir>` writes
// the ticket's screenshots.
test('a day bound has a calendar, whole in the window, inside the filter panel', async ({ page }) => {
  const shoot = async (name: string) => {
    if (!process.env.KAN1692_SHOTS) return
    await page.waitForTimeout(300)
    await page.screenshot({ path: `${process.env.KAN1692_SHOTS}/${name}.png` })
  }
  await page.setViewportSize({ width: 1440, height: 768 })
  await serveStock(page)
  await page.goto('/stock')
  await expect(page.getByText('S-000006')).toBeVisible()
  await page.getByRole('button', { name: 'Filter', exact: true }).click()
  await page.getByRole('button', { name: 'Einkaufsdatum', exact: true }).click()
  const panel = page.getByRole('group', { name: 'Einkaufsdatum' })
  const [low, high] = [panel.getByRole('textbox', { name: 'mindestens' }), panel.getByRole('textbox', { name: 'höchstens' })]
  await low.fill('2026')
  await panel.getByRole('button', { name: 'Kalender öffnen' }).nth(1).click()
  const calendar = page.getByRole('dialog', { name: 'Kalender' })
  await expect(calendar).toBeVisible()
  await page.waitForTimeout(300)
  const box = (await calendar.boundingBox())!
  expect(box.x).toBeGreaterThanOrEqual(0)
  expect(box.x + box.width).toBeLessThanOrEqual(1440)
  expect(box.y + box.height).toBeLessThanOrEqual(768)
  // Every corner of it is what the browser hits there: nothing clips or covers it.
  const covered = await calendar.evaluate((el) => {
    const r = el.getBoundingClientRect()
    return [[r.left + 6, r.top + 6], [r.right - 6, r.top + 6], [r.left + 6, r.bottom - 6], [r.right - 6, r.bottom - 6]].filter(
      ([x, y]) => !el.contains(document.elementFromPoint(x, y)),
    )
  })
  expect(covered).toEqual([])
  await shoot('kan1692-filter-calendar')
  await calendar.locator('table button').filter({ hasText: /^15$/ }).first().click()
  await expect(calendar).toHaveCount(0)
  await expect(high).toHaveValue(/^15\.\d{2}\.\d{4}$/)
  await expect(high).toBeFocused()
  await expect(low).toHaveValue('01.01.2026')
  await expect(page.locator('[data-chip-edit]')).toHaveCount(1)
  await shoot('kan1692-filter-range')

  await high.fill('31.02.2026')
  await low.focus()
  const refusal = panel.getByRole('alert')
  await expect(refusal).toContainText('Dieses Datum gibt es nicht')
  const [said, field] = [(await refusal.boundingBox())!, (await high.boundingBox())!]
  expect(said.y).toBeGreaterThan(field.y + field.height)
  expect(said.width).toBeGreaterThan(200)
  await shoot('kan1692-filter-refused')
})

// KAN-1651: «1. Inv.» read «08.09.20…» at any window width; the dates above have narrow digits and hid it.
for (const width of [1440, 1024]) {
  test(`«1. Inv.» shows a full date at ${width} px`, async ({ page }) => {
    const dates = ['2020-09-08', '2008-08-08', '2024-04-04', '2020-06-26', '2000-09-09', '2004-04-24']
    await page.setViewportSize({ width, height: 800 })
    await serveStock(page)
    await page.route('**/v1/inventory/stock-items?**', (route) => {
      const items = ROWS.map((r, i) => ({ ...r, firstRegistrationDate: dates[i] }))
      const counted = new URL(route.request().url()).searchParams.get('limit') === '1'
      return route.fulfill({ json: { items: counted ? [] : items, nextCursor: null, total: items.length, totalIsEstimate: false } })
    })
    await page.goto('/stock')
    await expect(page.getByText('S-000006')).toBeVisible()
    await page.evaluate(() => document.fonts.ready)
    const shown = dates.map((date) => date.split('-').reverse().join('.'))
    expect(await notInFull(page, shown)).toEqual([])
    if (process.env.KAN1651_SHOTS) await page.screenshot({ path: `${process.env.KAN1651_SHOTS}/kan1651-stock-list-${width}.png` })
  })
}

// KAN-1806: «km» read «142'300 …» at any window width: the column was 104 px, the mileages above have five digits.
for (const width of [1440, 1024]) {
  test(`«km» shows a six-digit mileage with its unit at ${width} px`, async ({ page }) => {
    const mileages = [142300, 888888, 999999, 100000, 456789, 203040]
    await page.setViewportSize({ width, height: 800 })
    await serveStock(page)
    await page.route('**/v1/inventory/stock-items?**', (route) => {
      const items = ROWS.map((r, i) => ({ ...r, odometerKm: mileages[i] }))
      const counted = new URL(route.request().url()).searchParams.get('limit') === '1'
      return route.fulfill({ json: { items: counted ? [] : items, nextCursor: null, total: items.length, totalIsEstimate: false } })
    })
    await page.goto('/stock')
    await expect(page.getByText('S-000006')).toBeVisible()
    await page.evaluate(() => document.fonts.ready)
    // As `formatKilometres` writes it: the Swiss group sign is a plain apostrophe («142'300 km»).
    const shown = mileages.map((km) => `${String(km).replace(/(\d{3})$/, "'$1")} km`)
    await expect(page.getByRole('cell', { name: shown[0] })).toBeVisible()
    expect(await notInFull(page, shown)).toEqual([])
    if (process.env.KAN1806_SHOTS) await page.screenshot({ path: `${process.env.KAN1806_SHOTS}/kan1806-stock-list-${width}.png` })
  })
}
