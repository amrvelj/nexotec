import { expect, type Page } from '@playwright/test'
import { serveStaffSession, test } from './fixtures'

// KAN-1207 (UIR-04, PR 1 and «Meine»): the Sales list on the toolbar line in a real browser. jsdom lays nothing
// out, so whether the queues show as one line of tabs with their counts, and the list keeps its
// columns whole at a normal window, is proved here. `KAN1207_SHOTS=<dir>` also writes the ticket's
// screenshots (exit criterion: a screenshot of each list).

const DEALS: [string, 'offer' | 'contract', string, string, string, string, string | null, string | null][] = [
  ['O-2026-0141', 'offer', 'open', 'Petra Zahler', 'VW Golf 1.5 TSI Life', '34900.00', 'Sara Seller', null],
  ['V-2026-0087', 'contract', 'confirmed', 'Garage Gerber AG', 'Skoda Octavia Combi RS', '46500.00', 'Marco Keller', null],
  ['O-2026-0139', 'offer', 'open', 'Laura Muster', 'Audi A3 Sportback 35 TFSI', '39800.00', null, '2026-12-20T09:00:00Z'],
  ['V-2026-0085', 'contract', 'open', 'Marco Bernasconi', 'Cupra Formentor VZ', '52300.00', 'Sara Seller', null],
  ['O-2026-0136', 'offer', 'cancelled', 'Sophie Favre', 'VW ID.4 Pro', '48900.00', 'Marco Keller', null],
]

const ROWS = DEALS.map(([number, entityType, status, contactLabel, vehicleLabel, grossPrice, ownerLabel, vehicleChangedAt], i) => ({
  id: `d-${i}`, tenantId: 'dealership-1', entityType, number, status,
  offerId: entityType === 'offer' ? `o-${i}` : null, offerNumber: entityType === 'offer' ? number : null,
  contractId: entityType === 'contract' ? `c-${i}` : null, contractNumber: entityType === 'contract' ? number : null,
  contactId: `k-${i}`, contactLabel, contactLocality: 'Bern', vehicleLabel, stockItemLabel: `S-00${410 + i}`,
  ownerUserId: ownerLabel ? 'u-1' : null, ownerLabel, grossPrice, margin: '2100.00', documentsCount: i % 3,
  vehicleChangedAt, contractSignedAt: null,
  // The signed contract: an agreed handover, its deposit overdue and its papers open.
  ...(status === 'confirmed'
    ? { deliveryDate: '2027-01-15', deliveryTime: '09:30', deliveryTentative: true, depositOverdue: true, papersOpen: true }
    : { deliveryDate: null, deliveryTime: null, deliveryTentative: false, depositOverdue: false, papersOpen: false }),
  version: 1, createdAt: `2026-12-${10 + i}T10:00:00Z`, updatedAt: `2026-12-${18 + i}T10:00:00Z`,
}))

async function serveDeals(page: Page) {
  await serveStaffSession(page)
  await page.route('**/v1/sales/deals?**', (route) => {
    const params = new URL(route.request().url()).searchParams
    const items = ROWS.filter(
      (r) =>
        (!params.get('entityType') || r.entityType === params.get('entityType')) &&
        (!params.get('ownerUserId') || r.ownerLabel === 'Sara Seller') &&
        (params.get('unassigned') !== 'true' || r.ownerLabel === null) &&
        (params.get('vehicleChanged') !== 'true' || r.vehicleChangedAt !== null) &&
        (params.get('handovers') !== 'true' || (r.entityType === 'contract' && r.status === 'confirmed')) &&
        params.getAll('filter').every((f) => (f.startsWith('entityType:in:') ? f.endsWith(r.entityType) : true)),
    )
    return route.fulfill({
      json: { items: params.get('limit') === '1' ? [] : items, nextCursor: null, total: items.length, totalIsEstimate: false },
    })
  })
}

/** Every heading and cell whose content does not fit its box (as the stock and contact lists' layout tests). */
async function cut(page: Page): Promise<string[]> {
  return page.evaluate(() => {
    const out: string[] = []
    for (const box of Array.from(document.querySelectorAll<HTMLElement>('[role="columnheader"], [role="cell"]'))) {
      const text = (box.textContent ?? '').trim()
      if (!text) continue
      const inner = Array.from(box.querySelectorAll<HTMLElement>('*')).concat(box)
      if (inner.some((e) => e.scrollWidth > e.clientWidth + 1 && getComputedStyle(e).overflow !== 'visible')) out.push(text.slice(0, 40))
    }
    return out
  })
}

async function shot(page: Page, name: string) {
  if (process.env.KAN1207_SHOTS) await page.screenshot({ path: `${process.env.KAN1207_SHOTS}/${name}.png` })
}

test('the queues are one line of tabs with counts, the columns as before, nothing cut', async ({ page }) => {
  await page.setViewportSize({ width: 1600, height: 900 })
  await serveDeals(page)
  await page.goto('/sales')
  await expect(page.getByText('O-2026-0141')).toBeVisible()
  for (const [name, count] of [['Alle', 5], ['Meine', 2], ['Offerten', 3], ['Verträge', 2], ['Nicht zugewiesen', 1], ['Fahrzeug geändert', 1], ['Übergaben', 1]] as const) {
    await expect(page.getByRole('button', { name: new RegExp(`^${name}, ${count}`) })).toBeVisible()
  }
  // One line: every tab's top edge on the search's line.
  const tops = await Promise.all(
    ['Alle', 'Übergaben'].map(async (name) => (await page.getByRole('button', { name: new RegExp(`^${name},`) }).boundingBox())!.y),
  )
  expect(Math.abs(tops[0] - tops[1])).toBeLessThan(2)
  await shot(page, 'kan1207-sales-list-1600')
  expect(await cut(page)).toEqual([])
})

test('a tab and a heading filter (screenshot)', async ({ page }) => {
  await page.setViewportSize({ width: 1600, height: 900 })
  await serveDeals(page)
  await page.goto('/sales')
  await expect(page.getByText('O-2026-0141')).toBeVisible()
  await page.getByRole('button', { name: /^Offerten,/ }).click()
  await expect(page.getByRole('row').filter({ hasText: 'V-2026-0087' })).toHaveCount(0)
  await page.getByRole('button', { name: /^Alle,/ }).click()
  await page.getByRole('button', { name: 'Filtern, sortieren, ausblenden: Art' }).click()
  await page.getByLabel('Vertrag', { exact: true }).click()
  await expect(page.getByRole('row').filter({ hasText: 'O-2026-0141' })).toHaveCount(0)
  await shot(page, 'kan1207-sales-list-type-filter-1600')
})

// KAN-1376 (H-4), KAN-1378 (H-9): the marks are in the view so that they are seen there — whole, without
// scrolling, at a 1440 px window with the sidebar open, beside the day, the time and the customer.
const MARKS = {
  de: ['Anzahlung überfällig', 'Papiere offen'],
  fr: ['Acompte en retard', 'Papiers en suspens'],
  it: ['Acconto scaduto', 'Documenti in sospeso'],
  en: ['Deposit overdue', 'Papers open'],
}
for (const [language, marks] of Object.entries(MARKS)) {
  test(`«Übergaben»: the marks are seen without scrolling at 1440 px (${language})`, async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 })
    await serveDeals(page)
    await page.route('**/v1/me/preferences/ui', (route) => route.fulfill({ json: { payload: { uiLanguage: language } } }))
    await page.goto('/sales?view=handovers')
    const row = page.getByRole('row').filter({ hasText: 'V-2026-0087' })
    await expect(row).toBeVisible()
    await expect(page.locator('html')).toHaveAttribute('lang', new RegExp(`^${language}`))
    // The row's menu stands frozen at the right edge: what is under it or beyond it is not seen.
    const edge = (await row.getByRole('cell').last().boundingBox())!.x
    for (const text of ['15.01.2027', '09:30', ...marks, 'Garage Gerber AG']) {
      const right = await row.getByText(text, { exact: true }).evaluate((element) => {
        const written = document.createRange()
        written.selectNodeContents(element)
        return written.getBoundingClientRect().right
      })
      expect(right, text).toBeLessThan(edge)
    }
    expect(await cut(page)).toEqual([])
    await shot(page, `kan1376-handovers-1440-${language}`)
  })
}

// KAN-1788 (Anto, 2026-12-27, 1 A): searched by its cancelled contract's number, the offer's row says so beside its
// own number — whole, in every language, while the sidebar is open at 1440 px; the search emptied, the column is
// as narrow as before.
const CANCELLED_CONTRACT = {
  de: 'Vertrag V-2026-0079 storniert',
  fr: 'Contrat V-2026-0079 annulé',
  it: 'Contratto V-2026-0079 annullato',
  en: 'Contract V-2026-0079 cancelled',
}
for (const [language, hint] of Object.entries(CANCELLED_CONTRACT)) {
  test(`a deal found by its cancelled contract says so, whole (${language})`, async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 })
    await serveDeals(page)
    await page.route('**/v1/sales/deals?*q=V-2026-0079*', (route) =>
      route.fulfill({
        json: { items: [{ ...ROWS[0], cancelledContractNumber: 'V-2026-0079' }], nextCursor: null, total: 1, totalIsEstimate: false },
      }),
    )
    await page.route('**/v1/me/preferences/ui', (route) => route.fulfill({ json: { payload: { uiLanguage: language } } }))
    await page.goto('/sales')
    const numberCell = page.getByRole('row').filter({ hasText: 'O-2026-0141' }).getByRole('cell').filter({ hasText: 'O-2026-0141' })
    await expect(numberCell).toBeVisible()
    await expect(page.locator('html')).toHaveAttribute('lang', new RegExp(`^${language}`))
    const before = (await numberCell.boundingBox())!.width

    const search = page.locator('input[data-shortcut="search"], [data-shortcut="search"] input').first()
    await search.fill('V-2026-0079')
    await expect(numberCell).toContainText(hint)
    await expect(page.getByRole('row').filter({ hasText: 'V-2026-0087' })).toHaveCount(0)
    expect(await cut(page)).toEqual([])
    await shot(page, `kan1788-cancelled-contract-1440-${language}`)

    await search.fill('')
    await expect(numberCell).not.toContainText(hint)
    expect((await numberCell.boundingBox())!.width).toBe(before)
  })
}
