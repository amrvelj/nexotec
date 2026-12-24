import { expect, type Page } from '@playwright/test'
import { serveStaffSession, test } from './fixtures'

// KAN-1302: at the compact row height (32 px) a pinned cell's padding (8 px above and below a line
// of about 20 px) made it taller than its row, and its white background covered the row's bottom
// divider: the line under each row started only after the pinned columns. In a real browser, at
// both heights: every cell, pinned or not, ends above its row's divider, fills its row's height
// above it (so what scrolls under a pinned cell never shows above or below it) and keeps its one
// line of text centred.

const NOW = '2026-12-22T09:00:00Z'
const ROWS = ['VW Golf VIII 1.5 eTSI Style DSG', 'Audi A4 Avant 40 TDI quattro', 'Škoda Octavia Combi RS 2.0 TSI'].map((vehicleLabel, i) => ({
  id: `s${i}`, stockNumber: `S-00000${i + 6}`, vehicleLabel, vin: `WVWZZZCDZMW12345${i}`, vehicleId: null, condition: 'used',
  conditionChangeTargets: [], lifecycleStatus: 'in_stock', reservationState: 'none', ageingBucket: 'green', daysInStock: 12,
  odometerKm: 42300, listPrice: '42700.00', effectivePrice: '27900.00', basePrice: null, bodyStyle: 'Limousine',
  exteriorColour: 'Delfingrau Metallic', firstRegistrationDate: '2021-03-15', inStockAt: NOW, leftStockAt: null, isInvoiceable: true,
  locationId: null, locationLabel: 'Thun', notionalInputTaxAmount: null, notionalInputTaxApplicable: false,
  notionalInputTaxOverridden: false, notionalInputTaxRate: null, orderDate: null, expectedDelivery: null, pipelineRef: null,
  purchaseDate: '2026-12-01', purchaseInvoiceRef: null, purchasePrice: '21500.00', supplierIsVatRegistered: true,
  supplierContactId: null, supplierLabel: 'Test Lieferant AG', valuationRefAmount: null, valuationRefId: null,
  valuationRefSource: null, valuationRefValuedAt: null, plate: `ZH 12052${i}`, createdAt: NOW, updatedAt: NOW, version: 1,
}))

async function openStock(page: Page) {
  await page.setViewportSize({ width: 1600, height: 900 })
  await serveStaffSession(page)
  await page.route('**/v1/inventory/stock-items?**', (route) => {
    const limit = new URL(route.request().url()).searchParams.get('limit')
    return route.fulfill({ json: { items: limit === '1' ? [] : ROWS, nextCursor: null, total: ROWS.length, totalIsEstimate: false } })
  })
  await page.route('**/v1/inventory/stock-items/figures**', (route) =>
    route.fulfill({ json: { vehicles: 3, stockValue: '64500.00', prices: '83700.00', averageDaysInStock: 12, overRedDays: 0 } }),
  )
  await page.goto('/stock')
  await expect(page.getByRole('cell', { name: 'S-000006', exact: true })).toBeVisible()
}

/** Each body cell measured against its row: what overlaps the divider, what leaves a gap above it,
 * and how far its one line of text sits off the cell's middle. */
async function measure(page: Page) {
  return page.evaluate(() => {
    const rows = Array.from(document.querySelectorAll<HTMLElement>('[role="row"]')).filter((r) => r.querySelector('[role="cell"]'))
    const out = { rows: rows.length, pinned: 0, overDivider: [] as string[], short: [] as string[], offCentre: [] as string[] }
    for (const row of rows) {
      const r = row.getBoundingClientRect()
      const style = getComputedStyle(row)
      const dividerTop = r.bottom - parseFloat(style.borderBottomWidth)
      // The totals row draws its line above it (`borderTop`): the cells fill what is inside.
      const innerTop = r.top + parseFloat(style.borderTopWidth)
      for (const cell of Array.from(row.querySelectorAll<HTMLElement>(':scope > [role="cell"]'))) {
        const c = cell.getBoundingClientRect()
        const name = `${(cell.textContent ?? '').trim().slice(0, 20) || '(empty)'} @${Math.round(r.top)}`
        if (getComputedStyle(cell).position === 'sticky') out.pinned += 1
        if (c.bottom > dividerTop + 0.5) out.overDivider.push(name)
        if (c.top > innerTop + 0.5 || c.bottom < dividerTop - 0.5) out.short.push(name)
        const text = cell.querySelector<HTMLElement>('[data-dg-cell-text]')
        if (text) {
          const t = text.getBoundingClientRect()
          if (Math.abs((t.top + t.bottom) / 2 - (c.top + c.bottom) / 2) > 1) out.offCentre.push(name)
        }
      }
    }
    return out
  })
}

for (const height of ['Kompakt', 'Luftig'] as const) {
  test(`at the row height «${height}» every row's divider runs under the pinned cells too`, async ({ page }) => {
    await openStock(page)
    if (height === 'Kompakt') {
      await page.getByRole('button', { name: 'Ansicht', exact: true }).click()
      await page.getByText('Kompakt', { exact: true }).click()
      await page.keyboard.press('Escape')
      await expect.poll(async () => (await page.getByRole('row').nth(1).boundingBox())?.height).toBe(32)
    } else {
      await expect.poll(async () => (await page.getByRole('row').nth(1).boundingBox())?.height).toBe(40)
    }
    const m = await measure(page)
    expect(m.rows).toBeGreaterThanOrEqual(ROWS.length)
    expect(m.pinned).toBeGreaterThan(0)
    expect(m.overDivider).toEqual([])
    expect(m.short).toEqual([])
    expect(m.offCentre).toEqual([])
    // The row menu's «⋯» keeps room for its focus halo (3.5 px, focusRing.css): no box around it
    // that clips vertically cuts into that room, at either height (review of KAN-1302).
    const cut = await page.evaluate(() => {
      const HALO = 3.5
      const out: string[] = []
      for (const button of Array.from(document.querySelectorAll<HTMLElement>('[role="row"] [role="cell"] button'))) {
        const b = button.getBoundingClientRect()
        for (let el = button.parentElement; el && el.getAttribute('role') !== 'row'; el = el.parentElement) {
          if (getComputedStyle(el).overflowY === 'visible') continue
          const r = el.getBoundingClientRect()
          if (b.top - HALO < r.top - 0.5 || b.bottom + HALO > r.bottom + 0.5) out.push(`${button.getAttribute('aria-label') ?? ''} @${Math.round(b.top)}`)
        }
      }
      return out
    })
    expect(cut).toEqual([])
  })
}
