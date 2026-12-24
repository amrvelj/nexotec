import { readFileSync } from 'node:fs'

import { expect, type Page } from '@playwright/test'
import { serveStaffSession, test } from './fixtures'

// KAN-1207 (UIR-04): Verwaltung › Support-Sitzungen on the toolbar line in a real browser — one tab «Alle» with
// the whole log's count, «Filter», «Ansicht», refresh; no search box (the log's endpoint does not search), no
// old views control. `KAN1207_SHOTS=<dir>` also writes the ticket's screenshots.

const GRID_SCHEMAS = JSON.parse(readFileSync(new URL('../src/api/gridSchemas.json', import.meta.url), 'utf8')) as Record<string, unknown>

const entry = (id: string, startedAt: string, staffName: string, targetUserName: string, reason: string, endedBy: string | null, active = false) => ({
  id, staffUserId: `s-${id}`, targetUserId: `u-${id}`, dealershipId: 'dealership-1', reason, startedAt,
  expiresAt: new Date(new Date(startedAt).getTime() + 3_600_000).toISOString(),
  endedAt: active ? null : new Date(new Date(startedAt).getTime() + 1_200_000).toISOString(), endedBy, active,
  staffName, targetUserName, dealershipName: 'Garage Muster AG',
})
const ENTRIES = [
  entry('1', '2026-12-24T08:40:00Z', 'Petra Support', 'Beat Verkauf', 'Offerte druckt das Logo nicht — Ticket 4712', null, true),
  entry('2', '2026-12-22T13:05:00Z', 'Marco Hilfe', 'Anna Keller', 'Import der Lagerliste hängt — Ticket 4698', 'user'),
  entry('3', '2026-12-19T10:15:00Z', 'Petra Support', 'Carla Gross', 'Rechte der Teileberaterin prüfen', 'staff'),
]

async function serve(page: Page) {
  await serveStaffSession(page)
  // Registered after the session's: answered first. A one-row read is the «Alle» tab's count.
  await page.route('**/v1/dealerships/*/support-sessions/grid-schema', (route) =>
    route.fulfill({ json: GRID_SCHEMAS['/v1/dealerships/{dealership_id}/support-sessions'] }),
  )
  // A filter on the state reads the sessions in that state, so «Alle 3» stays above the filtered grid's «1 von 1».
  await page.route('**/v1/dealerships/*/support-sessions?**', (route) => {
    const params = new URL(route.request().url()).searchParams
    const running = params.getAll('filter').some((f) => f.startsWith('state:'))
    const rows = params.get('limit') === '1' ? ENTRIES.slice(0, 1) : running ? ENTRIES.filter((e) => e.active) : ENTRIES
    return route.fulfill({ json: { items: rows, nextCursor: null, total: running ? rows.length : ENTRIES.length, totalIsEstimate: false } })
  })
}

async function shot(page: Page, name: string) {
  if (process.env.KAN1207_SHOTS) await page.screenshot({ path: `${process.env.KAN1207_SHOTS}/${name}.png` })
}

for (const width of [1440, 1600]) {
  test(`/administration/support-sessions at ${width} px: one tab «Alle» with the log's count, no search box`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 })
    await serve(page)
    await page.goto('/administration/support-sessions')
    await expect(page.getByText('Beat Verkauf').first()).toBeVisible()
    await expect(page.getByRole('button', { name: /^Alle, 3\b/ })).toBeVisible()
    await expect(page.locator('[data-views-trigger-label]')).toHaveCount(0)
    await expect(page.locator('[data-grid-toolbar] input')).toHaveCount(0)
    await expect(page.getByRole('button', { name: 'Filter', exact: true })).toBeVisible()
    await shot(page, `kan1207-support-log-${width}`)
  })
}

test('/administration/support-sessions: a link\'s state filter narrows the log, «Alle» keeps counting the whole log', async ({ page }) => {
  await page.setViewportSize({ width: 1600, height: 900 })
  await serve(page)
  const filters = JSON.stringify([{ id: 'p', fieldId: 'state', type: 'select', condition: 'is', value: 'running' }])
  await page.goto(`/administration/support-sessions?sessionFilters=${encodeURIComponent(filters)}`)
  await expect(page.getByText('Beat Verkauf').first()).toBeVisible()
  await expect(page.getByText('Anna Keller')).toHaveCount(0)
  await expect(page.getByRole('button', { name: /^Alle, 3\b/ })).toBeVisible()
  await expect(page.getByRole('button', { name: /^Filter, 1\b|^Filter 1$/ })).toBeVisible()
  await shot(page, 'kan1207-support-log-filtered-1600')
})

// The platform's staff page shows every Betrieb's log (or one staff member's) in a fixed box under the staff
// grid: the same line, with the Betrieb column.
const STAFF = [
  { id: '00000000-0000-7000-8000-000000000001', email: 'petra@nexotec.ch', firstName: 'Petra', lastName: 'Support', homeDealershipId: '00000000-0000-7000-8000-000000000002', homeDealershipName: 'Nexotec', inPlatformTenant: true, mfaEnrolled: true, runningSupportSessionId: null, status: 'active', version: 1 },
]
test('/platform/users at 1440 px: the support-session log on the line, with its Betrieb column and no search box', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 })
  await serveStaffSession(page)
  await page.route('**/v1/platform/staff?**', (route) => route.fulfill({ json: { items: STAFF, nextCursor: null, total: 1, totalIsEstimate: false } }))
  await page.route('**/v1/platform/support-sessions/grid-schema', (route) => route.fulfill({ json: GRID_SCHEMAS['/v1/platform/support-sessions'] }))
  await page.route('**/v1/platform/support-sessions?**', (route) => {
    const rows = new URL(route.request().url()).searchParams.get('limit') === '1' ? ENTRIES.slice(0, 1) : ENTRIES
    return route.fulfill({ json: { items: rows, nextCursor: null, total: ENTRIES.length, totalIsEstimate: false } })
  })
  await page.goto('/platform/users')
  await expect(page.getByText('Carla Gross').first()).toBeVisible()
  await expect(page.getByRole('button', { name: /^Alle, 3\b/ })).toBeVisible()
  await expect(page.locator('[data-grid-toolbar]').last().locator('input')).toHaveCount(0)
  await shot(page, 'kan1207-support-log-platform-1440')
})
