import { expect, type Page } from '@playwright/test'
import { serveStaffSession, test } from './fixtures'

// KAN-1207 (UIR-04): Verwaltung › Benutzer on the toolbar line in a real browser — «Alle» and each status as
// tabs with their counts, the search on the tabs' line, «Filter» and «Ansicht»; no chip row, no old action bar.
// `KAN1207_SHOTS=<dir>` also writes the ticket's screenshots.

const person = (id: string, firstName: string, lastName: string, status: string, role: string, lastLoginAt: string | null) => ({
  id, dealershipId: 'dealership-1', firstName, lastName, email: `${firstName.toLowerCase()}.${lastName.toLowerCase()}@example.ch`, phone: null,
  role, accessRoles: ['sales'], isDealerManager: id === 'u-1', employmentStatus: 'active', authIdentityId: `local:${id}`, status, version: 1,
  createdAt: '2026-01-01T00:00:00Z', updatedAt: '2026-01-01T00:00:00Z', createdBy: null, updatedBy: null, directDial: null,
  employeeNumber: null, department: null, lineManagerUserId: null, salesAdvisorCode: null, commissionRelevant: false,
  validFrom: null, validTo: null, invitedAt: '2026-01-01T00:00:00Z', lastLoginAt, deactivatedAt: null, deactivationReason: null,
  hasSignatureImage: false, correspondenceLanguage: null, signatureBlock: null, invitationExpiresAt: null, primaryLocationId: null,
  additionalLocationIds: [],
})
const PEOPLE = [
  person('u-1', 'Anna', 'Keller', 'active', 'sales', '2026-12-23T08:30:00Z'),
  person('u-2', 'Beat', 'Frei', 'invited', 'service_advisor', null),
  person('u-3', 'Carla', 'Gross', 'suspended', 'parts', '2026-11-02T16:10:00Z'),
]
const COUNTS: Record<string, number> = { all: 14, invited: 2, active: 10, suspended: 1, deactivated: 1 }

async function serve(page: Page) {
  await serveStaffSession(page)
  // Registered after the session's: answered first. A one-row read is a tab's count; the grid reads 50 a page.
  await page.route('**/v1/dealerships/*/users?**', (route) => {
    const params = new URL(route.request().url()).searchParams
    const status = params.get('status')
    if (params.get('limit') === '1') {
      return route.fulfill({ json: { items: PEOPLE.slice(0, 1), nextCursor: 'c', total: COUNTS[status ?? 'all'], totalIsEstimate: false } })
    }
    const rows = status ? PEOPLE.filter((p) => p.status === status) : PEOPLE
    return route.fulfill({ json: { items: rows, nextCursor: null, total: rows.length, totalIsEstimate: false } })
  })
  await page.route('**/v1/dealerships/*/locations', (route) => route.fulfill({ json: { items: [] } }))
}

async function shot(page: Page, name: string) {
  if (process.env.KAN1207_SHOTS) await page.screenshot({ path: `${process.env.KAN1207_SHOTS}/${name}.png` })
}

for (const width of [1440, 1600]) {
  test(`/administration/business/users at ${width} px: «Alle» and each status as tabs with counts, the search on the tabs' line`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 })
    await serve(page)
    await page.goto('/administration/business/users')
    await expect(page.getByText('Anna Keller').first()).toBeVisible()
    await expect(page.getByRole('button', { name: /^Alle, 14/ })).toBeVisible()
    await expect(page.getByRole('button', { name: /^Eingeladen, 2/ })).toBeVisible()
    await expect(page.locator('[data-views-trigger-label]')).toHaveCount(0)
    const tab = (await page.locator('[data-view-tab="all"]').boundingBox())!
    const search = (await page.locator('[data-grid-toolbar] input').first().boundingBox())!
    expect(search.y).toBeLessThan(tab.y + tab.height)
    await shot(page, `kan1207-users-${width}`)
  })
}

test('/administration/business/users: the «Eingeladen» tab', async ({ page }) => {
  await page.setViewportSize({ width: 1600, height: 900 })
  await serve(page)
  await page.goto('/administration/business/users')
  await expect(page.getByText('Anna Keller').first()).toBeVisible()
  await page.locator('[data-view-tab="invited"]').click()
  await expect(page.getByText('Anna Keller')).toHaveCount(0)
  await expect(page.getByText('Beat Frei').first()).toBeVisible()
  await shot(page, 'kan1207-users-invited-1600')
})
