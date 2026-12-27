import { expect, type Page } from '@playwright/test'
import { serveStaffSession, test } from './fixtures'

// KAN-1207 (UIR-04): the exports list on the toolbar line in a real browser — on Verwaltung › Erweitert › Datenexport and on the
// platform's offboarding page: «Alle», «Filter», «Ansicht» and refresh, no search (ADR-418), every heading's filter
// sign. `KAN1207_SHOTS=<dir>` also writes the ticket's screenshots.

const exportRow = (id: string, kind: string, status: string, createdAt: string, byteSize: number | null, reason: string | null = null) => ({
  id, dealershipId: 'dealership-1', kind, status, requestedBy: 'user-1', reason, createdAt,
  producedAt: status === 'requested' ? null : createdAt, byteSize, downloadExpiresAt: status === 'ready' ? '2026-12-31T09:00:00Z' : null,
  acknowledgedAt: id === 'e-2' ? '2026-11-03T10:00:00Z' : null, acknowledgedBy: null, expiredAt: null, failureReason: null, version: 1,
})
const ROWS = [
  exportRow('e-1', 'self_service', 'ready', '2026-12-24T08:00:00Z', 2_412_000),
  exportRow('e-2', 'self_service', 'expired', '2026-11-02T08:00:00Z', 1_904_000),
  exportRow('e-3', 'self_service', 'failed', '2026-10-15T08:00:00Z', null),
  exportRow('e-4', 'archive', 'ready', '2026-12-20T08:00:00Z', 2_390_000, 'Frühere Geschäftsführung, Ticket 4711'),
]

async function serve(page: Page) {
  await serveStaffSession(page)
  // Registered after the session's: answered first.
  await page.route('**/v1/dealerships/*/exports?**', (route) => route.fulfill({ json: { items: ROWS.filter((r) => r.kind === 'self_service'), nextCursor: null } }))
  await page.route('**/v1/platform/dealerships/*/exports?**', (route) => route.fulfill({ json: { items: ROWS, nextCursor: null } }))
  await page.route('**/v1/dealerships?**', (route) =>
    route.fulfill({ json: { items: [{ id: 'dealership-1', legalName: 'Garage Muster AG', status: 'active' }], nextCursor: null } }),
  )
  await page.route('**/v1/platform/dealerships/*/offboarding', (route) =>
    route.fulfill({
      json: {
        dealershipId: 'dealership-1', legalName: 'Garage Muster AG', status: 'active', version: 1, refusal: 'export_not_acknowledged',
        acknowledgedExportId: null, acknowledgedExportProducedAt: null, lastWriteAt: '2026-12-24T07:00:00Z', offboardedAt: null, retentionUntil: null,
      },
    }),
  )
}

async function shot(page: Page, name: string) {
  if (process.env.KAN1207_SHOTS) await page.screenshot({ path: `${process.env.KAN1207_SHOTS}/${name}.png`, fullPage: true })
}

for (const width of [1440, 1600]) {
  test(`/administration/advanced/export at ${width} px: «Alle», «Filter», «Ansicht» and refresh on the line, no search`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 })
    await serve(page)
    await page.goto('/administration/advanced/export')
    await expect(page.getByText('Fehlgeschlagen')).toBeVisible()
    await expect(page.getByRole('button', { name: /^Alle, 3\b/ })).toBeVisible()
    await expect(page.locator('[data-grid-toolbar] input')).toHaveCount(0)
    await expect(page.getByRole('button', { name: 'Filter', exact: true })).toBeVisible()
    await expect(page.getByRole('button', { name: 'Ansicht', exact: true })).toBeVisible()
    // Every heading has its filter sign.
    for (const column of ['Angefordert', 'Status', 'Erstellt', 'Download bis', 'Grösse', 'Erhalt bestätigt']) {
      await expect(page.getByRole('button', { name: `Filtern, sortieren, ausblenden: ${column}`, exact: true })).toBeAttached()
    }
    await shot(page, `kan1207-exports-${width}`)
  })
}

test('/administration/advanced/export: a link\'s «Status ist Bereit», «Alle» keeps counting', async ({ page }) => {
  await page.setViewportSize({ width: 1600, height: 900 })
  await serve(page)
  const filters = JSON.stringify([{ id: 'p', fieldId: 'status', type: 'select', condition: 'is', value: 'ready' }])
  await page.goto(`/administration/advanced/export?dataExportsFilters=${encodeURIComponent(filters)}`)
  await expect(page.getByText('Bereit').first()).toBeVisible()
  await expect(page.getByText('Fehlgeschlagen')).toHaveCount(0)
  await expect(page.getByRole('button', { name: /^Alle, 3\b/ })).toBeVisible()
  await shot(page, 'kan1207-exports-filtered-1600')
})

test('/platform/dealerships/offboarding at 1600 px: the kind and the reason on the line too', async ({ page }) => {
  await page.setViewportSize({ width: 1600, height: 900 })
  await serve(page)
  await page.goto('/platform/dealerships/offboarding?dealershipId=dealership-1')
  await expect(page.getByText('Frühere Geschäftsführung, Ticket 4711')).toBeVisible()
  await expect(page.getByRole('button', { name: /^Alle, 4\b/ })).toBeVisible()
  // Every value but the reason whole: no cell of the other columns ends in «…» (`ui-grid-keys.md`).
  const cut = await page.locator('[role="cell"]').evaluateAll((cells) =>
    cells
      .filter((cell) => {
        const text = (cell.textContent ?? '').trim()
        if (!text || text.includes('Geschäftsführung')) return false
        const boxes = Array.from(cell.querySelectorAll<HTMLElement>('*')).concat(cell as HTMLElement)
        return boxes.some((e) => e.scrollWidth > e.clientWidth + 1 && getComputedStyle(e).overflow !== 'visible')
      })
      .map((cell) => cell.textContent),
  )
  expect(cut).toEqual([])
  // …and every column on screen: nothing in the grid scrolls sideways.
  const scrolls = await page.getByRole('table').evaluate((table) => {
    const out: number[] = []
    for (let e: HTMLElement | null = table as HTMLElement; e; e = e.parentElement) {
      if (/(auto|scroll)/.test(getComputedStyle(e).overflowX)) out.push(e.scrollWidth - e.clientWidth)
    }
    return out
  })
  // The kit's scroll box is 3 px wider than its frame even with no rows (measured on an empty grid); a column pushed out
  // is tens of pixels.
  expect(scrolls.every((overflow) => overflow <= 3), `sideways: ${scrolls.join(', ')}`).toBe(true)
  await shot(page, 'kan1207-offboarding-exports-1600')
})
