import { readFileSync } from 'node:fs'

import { expect, type Page } from '@playwright/test'
import { serveStaffSession, test } from './fixtures'

// KAN-1207 (UIR-04): Verwaltung › Erweitert › Support-Sitzungen on the toolbar line in a real browser — one tab «Alle» with
// the whole log's count, «Filter», «Ansicht», refresh; no search box (the log's endpoint does not search), no
// old views control. `KAN1207_SHOTS=<dir>` also writes the ticket's screenshots. Since KAN-914 the page holds a
// second list below, «Änderungen durch Nexotec», on the same line: each is a region of its own name.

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

const CHANGES = [
  {
    id: 'c-1', createdAt: '2026-12-23T09:12:00Z', staffName: 'Petra Support', area: 'business', kind: 'changed',
    subject: null, subjectCode: null, changes: [{ field: 'legalName', hasValues: true, before: 'Garage Muster', after: 'Garage Muster AG' }],
    reason: 'Umfirmierung gemäss Handelsregister vom 1. Dezember',
  },
]

async function serveChanges(page: Page) {
  await page.route('**/v1/dealerships/*/staff-changes/grid-schema', (route) =>
    route.fulfill({ json: GRID_SCHEMAS['/v1/dealerships/{dealership_id}/staff-changes'] }),
  )
  await page.route('**/v1/dealerships/*/staff-changes?**', (route) =>
    route.fulfill({ json: { items: CHANGES, nextCursor: null, total: 1, totalIsEstimate: false } }),
  )
}

// The bar's title is «Support-Sitzungen», so the list under it is «Sitzungen» (KAN-946: a title is said once).
const sessionsList = (page: Page) => page.getByRole('region', { name: 'Sitzungen', exact: true })
const changesList = (page: Page) => page.getByRole('region', { name: 'Änderungen durch Nexotec', exact: true })

async function shot(page: Page, name: string) {
  if (process.env.KAN1207_SHOTS) await page.screenshot({ path: `${process.env.KAN1207_SHOTS}/${name}.png` })
}

for (const width of [1440, 1600]) {
  test(`/administration/advanced/support-sessions at ${width} px: one tab «Alle» with the log's count, no search box`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 })
    await serve(page)
    await page.goto('/administration/advanced/support-sessions')
    const sessions = sessionsList(page)
    await expect(sessions.getByText('Beat Verkauf').first()).toBeVisible()
    await expect(sessions.getByRole('button', { name: /^Alle, 3\b/ })).toBeVisible()
    await expect(page.locator('[data-views-trigger-label]')).toHaveCount(0)
    await expect(page.locator('[data-grid-toolbar] input')).toHaveCount(0)
    await expect(sessions.getByRole('button', { name: 'Filter', exact: true })).toBeVisible()
    await shot(page, `kan1207-support-log-${width}`)
  })
}

// KAN-914 (D-A-54): the reason is what the Betriebs-Admin opens the second list for, and it is the last column.
for (const width of [1440, 1600]) {
  test(`«Änderungen durch Nexotec» at ${width} px shows every column, the reason last, without scrolling sideways`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 })
    await serve(page)
    await serveChanges(page)
    await page.goto('/administration/advanced/support-sessions')
    const changes = changesList(page)
    await expect(changes.getByText('Petra Support')).toBeVisible()
    await expect(changes.getByRole('button', { name: /^Alle, 1\b/ })).toBeVisible()
    await expect(changes.getByRole('button', { name: 'Filter', exact: true })).toBeVisible()
    const spill = await changes.locator('.dg-scroll').evaluate((scroller) => scroller.scrollWidth - scroller.clientWidth)
    expect(spill).toBeLessThanOrEqual(1)
    await expect(changes.getByText(/^Umfirmierung/)).toBeInViewport()
    await shot(page, `kan914-changes-by-nexotec-${width}`)
  })
}

test('/administration/advanced/support-sessions: a link\'s state filter narrows the log, «Alle» keeps counting the whole log', async ({ page }) => {
  await page.setViewportSize({ width: 1600, height: 900 })
  await serve(page)
  const filters = JSON.stringify([{ id: 'p', fieldId: 'state', type: 'select', condition: 'is', value: 'running' }])
  await page.goto(`/administration/advanced/support-sessions?sessionFilters=${encodeURIComponent(filters)}`)
  await expect(page.getByText('Beat Verkauf').first()).toBeVisible()
  await expect(page.getByText('Anna Keller')).toHaveCount(0)
  await expect(page.getByRole('button', { name: /^Alle, 3\b/ })).toBeVisible()
  await expect(page.getByRole('button', { name: /^Filter, 1\b|^Filter 1$/ })).toBeVisible()
  await shot(page, 'kan1207-support-log-filtered-1600')
})

// The platform's staff page shows every Betrieb's log (or one staff member's) under the staff grid: the same
// line, with the Betrieb column, in the page's flow (KAN-1583: no fixed box).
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

// KAN-1583: the log sat in a 360 px box the kit's card did not fill — a short log left the box half empty, a long
// one grew past it over what followed. Now the card is the log's whole extent: it ends where its parent ends, and
// many sessions scroll inside the card's own scroller.
async function platformLog(page: Page, entries: ReturnType<typeof entry>[]) {
  await serveStaffSession(page)
  await page.route('**/v1/platform/staff?**', (route) => route.fulfill({ json: { items: STAFF, nextCursor: null, total: 1, totalIsEstimate: false } }))
  await page.route('**/v1/platform/support-sessions/grid-schema', (route) => route.fulfill({ json: GRID_SCHEMAS['/v1/platform/support-sessions'] }))
  await page.route('**/v1/platform/support-sessions?**', (route) => {
    const rows = new URL(route.request().url()).searchParams.get('limit') === '1' ? entries.slice(0, 1) : entries
    return route.fulfill({ json: { items: rows, nextCursor: null, total: entries.length, totalIsEstimate: false } })
  })
  await page.goto('/platform/users')
  await expect(page.getByText(entries[0]!.targetUserName).first()).toBeVisible()
  // The log's card: the kit's grid root around the last scroller on the page.
  return page.locator('.dg-scroll').last().evaluate((scroller) => {
    const card = scroller.parentElement!
    const parent = card.parentElement!
    const box = card.getBoundingClientRect()
    return {
      cardBottom: box.bottom,
      parentBottom: parent.getBoundingClientRect().bottom,
      overflowing: [...parent.children].some((sibling) => sibling !== card && sibling.getBoundingClientRect().top < box.bottom - 1 && sibling.getBoundingClientRect().top > box.top),
      scrollsInside: scroller.scrollHeight > scroller.clientHeight + 1,
      scrollerHeight: scroller.clientHeight,
      viewport: window.innerHeight,
    }
  })
}

test('/platform/users: a short support-session log leaves no empty box under its card', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 })
  const log = await platformLog(page, ENTRIES)
  expect(Math.abs(log.parentBottom - log.cardBottom)).toBeLessThanOrEqual(1)
  expect(log.scrollsInside).toBe(false)
})

test('/platform/users: the staff grid leaves no empty box above the log\'s heading', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 })
  await platformLog(page, ENTRIES)
  // The staff grid's card (one member) and the log's heading: only the page's gap between them, never a box's rest.
  const gap = await page.locator('.dg-scroll').first().evaluate((scroller) => {
    const card = scroller.parentElement!
    const heading = [...document.querySelectorAll('h4')].find((h) => h.getBoundingClientRect().top > card.getBoundingClientRect().top)!
    return heading.getBoundingClientRect().top - card.getBoundingClientRect().bottom
  })
  expect(gap).toBeGreaterThanOrEqual(0)
  expect(gap).toBeLessThanOrEqual(48)
})

test('/platform/users: a long support-session log scrolls inside its card and overruns nothing', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 })
  const many = Array.from({ length: 40 }, (_, i) =>
    entry(`m${i}`, new Date(Date.UTC(2026, 11, 24, 8) - i * 3_600_000).toISOString(), 'Petra Support', `Kunde ${i + 1}`, `Ticket ${4800 + i}`, 'staff'),
  )
  const log = await platformLog(page, many)
  expect(log.scrollsInside).toBe(true)
  expect(log.scrollerHeight).toBeLessThanOrEqual(Math.ceil(log.viewport * 0.7))
  expect(Math.abs(log.parentBottom - log.cardBottom)).toBeLessThanOrEqual(1)
  expect(log.overflowing).toBe(false)
  await shot(page, 'kan1583-support-log-platform-40-rows')
})
