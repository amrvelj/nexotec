import { expect, type Page } from '@playwright/test'
import { serveStaffSession, test } from './fixtures'

// KAN-1207 (UIR-04): the valuations list on the toolbar line in a real browser — its six queues as one
// line of tabs with counts, its default columns whole at a normal window. `KAN1207_SHOTS=<dir>` also
// writes the ticket's screenshots (exit criterion: a screenshot of each list).

const CARS: [string, string, string, string, string | null, string, string, string][] = [
  ['B-000211', 'valid', 'Skoda', 'Octavia Combi RS', 'Didier Perrin', '14500.00', 'ZH123456', '2027-01-06T22:59:59Z'],
  ['B-000210', 'valid', 'VW', 'Golf 1.5 TSI Life', null, '18900.00', 'BE45021', '2026-12-28T22:59:59Z'],
  ['B-000208', 'expired', 'Audi', 'A3 Sportback 35 TFSI', 'Laura Muster', '21200.00', 'LU88812', '2026-12-10T22:59:59Z'],
  ['B-000205', 'used', 'Cupra', 'Formentor VZ', 'Marco Bernasconi', '27400.00', 'TI300124', '2026-12-15T22:59:59Z'],
  ['B-000201', 'draft', 'Toyota', 'Yaris Hybrid', 'Sophie Favre', '9800.00', 'VD551203', '2026-12-31T22:59:59Z'],
]

const ROWS = CARS.map(([valuationNumber, status, vehicleMake, vehicleModel, contactLabel, finalOffer, vehiclePlate, validUntil], i) => ({
  id: `val-${i}`, valuationNumber, status, source: i % 2 ? 'auto_i_dat' : 'manual', hasSignedContract: false,
  contactId: contactLabel ? `k-${i}` : null, contactLabel, vehicleId: null, vehicleMake, vehicleModel, vehicleTrim: null,
  vehicleVin: null, vehicleFirstRegistration: null, vehiclePlate, mileage: 40000 + i * 13000, finalOffer, providerValue: null,
  note: null, deductions: [], version: 1, validFrom: '2026-12-01', validUntil, usedAt: null,
  createdAt: `2026-12-${10 + i}T09:30:00Z`, updatedAt: `2026-12-${12 + i}T09:30:00Z`, configurationLabel: null,
}))

const QUEUE: Record<string, (r: (typeof ROWS)[number]) => boolean> = {
  valid: (r) => r.status === 'valid',
  expiring_soon: (r) => r.valuationNumber === 'B-000210',
  expired: (r) => r.status === 'expired',
  unattached: (r) => r.contactLabel === null,
  mine: (r) => r.source === 'manual',
}

async function serveValuations(page: Page) {
  await serveStaffSession(page)
  await page.route('**/v1/valuations?**', (route) => {
    const params = new URL(route.request().url()).searchParams
    const chip = params.get('chip')
    const items = ROWS.filter((r) => !chip || QUEUE[chip](r))
    return route.fulfill({
      json: { items: params.get('limit') === '1' ? [] : items, nextCursor: null, total: items.length, totalIsEstimate: false },
    })
  })
}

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

test('the queues are one line of tabs with counts, the default columns whole', async ({ page }) => {
  await page.setViewportSize({ width: 1600, height: 900 })
  await serveValuations(page)
  await page.goto('/valuations')
  await expect(page.getByText('B-000211')).toBeVisible()
  for (const [name, count] of [['Alle', 5], ['Gültig', 2], ['Läuft ab', 1], ['Abgelaufen', 1], ['Ohne Kontakt', 1], ['Meine', 3]] as const) {
    await expect(page.getByRole('button', { name: new RegExp(`^${name}, ${count}`) })).toBeVisible()
  }
  const tops = await Promise.all(
    ['Alle', 'Meine'].map(async (name) => (await page.getByRole('button', { name: new RegExp(`^${name},`) }).boundingBox())!.y),
  )
  expect(Math.abs(tops[0] - tops[1])).toBeLessThan(2)
  await shot(page, 'kan1207-valuations-list-1600')
  expect(await cut(page)).toEqual([])
})

test('at 1920 px every default column is on screen, nothing cut', async ({ page }) => {
  await page.setViewportSize({ width: 1920, height: 900 })
  await serveValuations(page)
  await page.goto('/valuations')
  await expect(page.getByText('B-000211')).toBeVisible()
  const lastRight = await page.evaluate(() => {
    const heads = Array.from(document.querySelectorAll<HTMLElement>('[role="columnheader"]')).filter((h) => (h.textContent ?? '').trim())
    return Math.max(...heads.map((h) => h.getBoundingClientRect().right))
  })
  expect(lastRight).toBeLessThanOrEqual(1920)
  await expect(page.getByRole('columnheader', { name: /^Gültig bis/ })).toBeInViewport()
  expect(await cut(page)).toEqual([])
  await shot(page, 'kan1207-valuations-list-1920')
})

test('a tab and a heading filter (screenshot)', async ({ page }) => {
  await page.setViewportSize({ width: 1600, height: 900 })
  await serveValuations(page)
  await page.goto('/valuations')
  await expect(page.getByText('B-000211')).toBeVisible()
  await page.getByRole('button', { name: /^Gültig,/ }).click()
  await expect(page.getByRole('row').filter({ hasText: 'B-000208' })).toHaveCount(0)
  await page.getByRole('button', { name: 'Filtern, sortieren, ausblenden: Status' }).click()
  await expect(page.getByRole('dialog')).toBeVisible()
  await page.waitForTimeout(300)
  await shot(page, 'kan1207-valuations-list-status-filter-1600')
})
