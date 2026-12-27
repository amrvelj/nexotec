import { expect, type Page } from '@playwright/test'
import { serveStaffSession, test } from './fixtures'

// KAN-1207 (UIR-04): Kontowiederherstellung's result on the toolbar line in a real browser — «Alle», «Filter»,
// «Ansicht» and refresh under the search form, every heading's filter sign, no toolbar search.
// `KAN1207_SHOTS=<dir>` also writes the ticket's screenshots.

const account = (id: string, firstName: string, lastName: string, over: Record<string, unknown> = {}) => ({
  id, dealershipId: 'd-1', dealershipName: 'Garage Muster AG', email: `${firstName.toLowerCase()}.${lastName.toLowerCase()}@garage-muster.ch`,
  firstName, lastName, status: 'active', isDealerManager: false, isPlatformStaff: false, hasPassword: true, lockedUntil: null,
  failedLoginAttempts: 0, mfaEnrolled: true, openSessions: 1, version: 1, ...over,
})
const ROWS = [
  account('u-1', 'Anna', 'Keller', { isDealerManager: true, lockedUntil: '2026-12-25T09:15:00Z', failedLoginAttempts: 5, openSessions: 2 }),
  account('u-2', 'Beat', 'Frei', { mfaEnrolled: false, openSessions: 0 }),
  account('u-3', 'Chiara', 'Rossi', { status: 'invited', hasPassword: false, mfaEnrolled: false, openSessions: 0 }),
  account('u-4', 'Daniel', 'Meier', { failedLoginAttempts: 2 }),
]

async function serve(page: Page) {
  await serveStaffSession(page)
  // Registered after the session's: answered first.
  await page.route('**/v1/dealerships?**', (route) =>
    route.fulfill({ json: { items: [{ id: 'd-1', legalName: 'Garage Muster AG', tradeName: null, status: 'active' }], nextCursor: null } }),
  )
  await page.route('**/v1/platform/users?**', (route) => route.fulfill({ json: { items: ROWS, nextCursor: null } }))
}

async function shot(page: Page, name: string) {
  if (process.env.KAN1207_SHOTS) await page.screenshot({ path: `${process.env.KAN1207_SHOTS}/${name}.png` })
}

for (const width of [1440, 1600]) {
  test(`/platform/dealerships/account-recovery at ${width} px: the result on the toolbar line, every heading filters`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 })
    await serve(page)
    await page.goto('/platform/dealerships/account-recovery?dealershipId=d-1')
    await expect(page.getByText('Anna Keller')).toBeVisible()
    await expect(page.getByRole('button', { name: /^Alle, 4\b/ })).toBeVisible()
    await expect(page.locator('[data-grid-toolbar] input')).toHaveCount(0)
    await expect(page.getByRole('button', { name: 'Filter', exact: true })).toBeVisible()
    // The always-shown columns; «Zweiter Faktor», «Offene Sitzungen» and «Passwort» join as the width allows.
    for (const column of ['Name', 'Betrieb', 'Status', 'Rollen', 'Sperre']) {
      await expect(page.getByRole('button', { name: `Filtern, sortieren, ausblenden: ${column}`, exact: true })).toBeAttached()
    }
    await shot(page, `kan1207-recovery-${width}`)
  })
}

test('/platform/dealerships/account-recovery: a link\'s «Sperre ist Gesperrt», «Alle» keeps counting', async ({ page }) => {
  await page.setViewportSize({ width: 1600, height: 900 })
  await serve(page)
  const filters = JSON.stringify([{ id: 'p', fieldId: 'lockout', type: 'select', condition: 'is', value: 'locked' }])
  await page.goto(`/platform/dealerships/account-recovery?dealershipId=d-1&filters=${encodeURIComponent(filters)}`)
  await expect(page.getByText('Anna Keller')).toBeVisible()
  await expect(page.getByText('Beat Frei')).toHaveCount(0)
  await expect(page.getByRole('button', { name: /^Alle, 4\b/ })).toBeVisible()
  await shot(page, 'kan1207-recovery-filtered-1600')
})

test('/platform/dealerships/account-recovery at 1600 px: every value whole, nothing scrolls sideways', async ({ page }) => {
  await page.setViewportSize({ width: 1600, height: 900 })
  await serve(page)
  await page.goto('/platform/dealerships/account-recovery?dealershipId=d-1')
  await expect(page.getByText('Anna Keller')).toBeVisible()
  const cut = await page.locator('[role="cell"]').evaluateAll((cells) =>
    cells
      .filter((cell) => {
        if (!(cell.textContent ?? '').trim()) return false
        const boxes = Array.from(cell.querySelectorAll<HTMLElement>('*')).concat(cell as HTMLElement)
        return boxes.some((e) => e.scrollWidth > e.clientWidth + 1 && getComputedStyle(e).overflow !== 'visible')
      })
      .map((cell) => cell.textContent),
  )
  expect(cut).toEqual([])
  // …and nothing scrolls sideways: the automatic columns join only as far as they fit. The kit's scroll box is 3 px
  // wider than its frame even with no rows; a column pushed out is tens of pixels.
  const sideways = await page.getByRole('table').evaluate((table) => {
    for (let e: HTMLElement | null = table as HTMLElement; e; e = e.parentElement) {
      if (/(auto|scroll)/.test(getComputedStyle(e).overflowX)) return e.scrollWidth - e.clientWidth
    }
    return 0
  })
  expect(sideways).toBeLessThanOrEqual(3)
  await shot(page, 'kan1207-recovery-1600-fit')
})

test('/platform/dealerships/account-recovery at 2400 px: all eight columns, each heading with its filter sign', async ({ page }) => {
  await page.setViewportSize({ width: 2400, height: 900 })
  await serve(page)
  await page.goto('/platform/dealerships/account-recovery?dealershipId=d-1')
  await expect(page.getByText('Anna Keller')).toBeVisible()
  for (const column of ['Name', 'Betrieb', 'Status', 'Rollen', 'Sperre', 'Passwort', 'Zweiter Faktor', 'Offene Sitzungen']) {
    await expect(page.getByRole('button', { name: `Filtern, sortieren, ausblenden: ${column}`, exact: true })).toBeAttached()
  }
})
