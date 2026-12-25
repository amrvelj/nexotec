import { readFileSync } from 'node:fs'

import { expect, type Page } from '@playwright/test'
import { serveStaffSession, test } from './fixtures'

// KAN-1207 (UIR-04): Plattform-Benutzer's staff list on the toolbar line in a real browser — «Alle», «Filter»,
// «Ansicht» and refresh, every heading's filter sign, no toolbar search; the support-session log below keeps its own
// line. `KAN1207_SHOTS=<dir>` also writes the ticket's screenshots.

const GRID_SCHEMAS = JSON.parse(readFileSync(new URL('../src/api/gridSchemas.json', import.meta.url), 'utf8')) as Record<string, unknown>

const holder = (n: number, firstName: string, lastName: string, over: Record<string, unknown> = {}) => ({
  id: `00000000-0000-7000-8000-00000000000${n}`, email: `${firstName.toLowerCase()}.${lastName.toLowerCase()}@nexotec.ch`, firstName, lastName,
  homeDealershipId: '00000000-0000-7000-8000-000000000009', homeDealershipName: 'Nexotec', inPlatformTenant: true, mfaEnrolled: true,
  runningSupportSessionId: null, status: 'active', version: 1, ...over,
})
const STAFF = [
  holder(1, 'Petra', 'Support', { runningSupportSessionId: '00000000-0000-7000-8000-000000000101' }),
  holder(2, 'Marco', 'Hilfe', { inPlatformTenant: false, homeDealershipName: 'Garage Muster AG', mfaEnrolled: false }),
  holder(3, 'Chiara', 'Rossi', { status: 'invited', mfaEnrolled: false }),
]

async function serve(page: Page) {
  await serveStaffSession(page)
  // Registered after the session's: answered first.
  await page.route('**/v1/platform/staff?**', (route) => route.fulfill({ json: { items: STAFF, nextCursor: null } }))
  await page.route('**/v1/platform/support-sessions/grid-schema', (route) => route.fulfill({ json: GRID_SCHEMAS['/v1/platform/support-sessions'] }))
  await page.route('**/v1/platform/support-sessions?**', (route) => route.fulfill({ json: { items: [], nextCursor: null, total: 0, totalIsEstimate: false } }))
}

async function shot(page: Page, name: string) {
  if (process.env.KAN1207_SHOTS) await page.screenshot({ path: `${process.env.KAN1207_SHOTS}/${name}.png` })
}

const staffGrid = (page: Page) => page.getByRole('table', { name: 'Plattform-Benutzer' })
const staffToolbar = (page: Page) => page.locator('[data-grid-toolbar]').first()

for (const width of [1440, 1600]) {
  test(`/platform/users at ${width} px: the staff list on the toolbar line, every heading filters, every value whole`, async ({ page }) => {
    await page.setViewportSize({ width, height: 1000 })
    await serve(page)
    await page.goto('/platform/users')
    await expect(staffGrid(page).getByText('Petra Support')).toBeVisible()
    await expect(staffToolbar(page).getByRole('button', { name: /^Alle, 3\b/ })).toBeVisible()
    await expect(staffToolbar(page).locator('input')).toHaveCount(0)
    await expect(staffToolbar(page).getByRole('button', { name: 'Filter', exact: true })).toBeVisible()
    // The always-shown columns; «Zweiter Faktor» and «Support-Sitzung» join as the width allows — both at 1600 px.
    const shown = width >= 1600 ? ['Name', 'E-Mail', 'Status', 'Konto', 'Zweiter Faktor', 'Support-Sitzung'] : ['Name', 'E-Mail', 'Status', 'Konto']
    for (const column of shown) {
      await expect(staffGrid(page).getByRole('button', { name: `Filtern, sortieren, ausblenden: ${column}`, exact: true })).toBeAttached()
    }
    const cut = await staffGrid(page).locator('[role="cell"]').evaluateAll((cells) =>
      cells
        .filter((cell) => {
          if (!(cell.textContent ?? '').trim()) return false
          const boxes = Array.from(cell.querySelectorAll<HTMLElement>('*')).concat(cell as HTMLElement)
          return boxes.some((e) => e.scrollWidth > e.clientWidth + 1 && getComputedStyle(e).overflow !== 'visible')
        })
        .map((cell) => cell.textContent),
    )
    expect(cut).toEqual([])
    // Nothing scrolls sideways; the kit's scroll box is 3 px wider than its frame even with no rows.
    const sideways = await staffGrid(page).evaluate((table) => {
      for (let e: HTMLElement | null = table as HTMLElement; e; e = e.parentElement) {
        if (/(auto|scroll)/.test(getComputedStyle(e).overflowX)) return e.scrollWidth - e.clientWidth
      }
      return 0
    })
    expect(sideways).toBeLessThanOrEqual(3)
    await shot(page, `kan1207-platform-staff-${width}`)
  })
}

test('/platform/users: a link\'s «Zweiter Faktor ist Fehlt», «Alle» keeps counting, the log unfiltered', async ({ page }) => {
  await page.setViewportSize({ width: 1600, height: 1000 })
  await serve(page)
  const filters = JSON.stringify([{ id: 'p', fieldId: 'mfa', type: 'select', condition: 'is', value: 'no' }])
  await page.goto(`/platform/users?staffFilters=${encodeURIComponent(filters)}`)
  await expect(staffGrid(page).getByText('Marco Hilfe')).toBeVisible()
  await expect(staffGrid(page).getByText('Petra Support')).toHaveCount(0)
  await expect(staffToolbar(page).getByRole('button', { name: /^Alle, 3\b/ })).toBeVisible()
  await shot(page, 'kan1207-platform-staff-filtered-1600')
})

test('/platform/users at 1920 px: all six columns, each heading with its filter sign', async ({ page }) => {
  await page.setViewportSize({ width: 1920, height: 1000 })
  await serve(page)
  await page.goto('/platform/users')
  await expect(staffGrid(page).getByText('Petra Support')).toBeVisible()
  for (const column of ['Name', 'E-Mail', 'Status', 'Konto', 'Zweiter Faktor', 'Support-Sitzung']) {
    await expect(staffGrid(page).getByRole('button', { name: `Filtern, sortieren, ausblenden: ${column}`, exact: true })).toBeAttached()
  }
})
