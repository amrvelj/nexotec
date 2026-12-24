import { expect, type Page } from '@playwright/test'
import { serveStaffSession, test } from './fixtures'

// KAN-1207 (UIR-04): Providers › connections on the toolbar line in a real browser — one tab «Alle» with
// every connection's count, the search on the tabs' line, «Ansicht»; no old action bar, no views control.
// `KAN1207_SHOTS=<dir>` also writes the ticket's screenshots.

const connection = (id: string, displayName: string, tenantLabel: string, providerCode: string, environment: string, status: string) => ({
  id, tenantId: `d-${id}`, tenantLabel, providerId: 'prov-1', providerCode, displayName, environment, status, enabled: true,
  config: {}, lastVerifiedAt: '2026-12-20T09:00:00Z', lastError: null, secretSlots: [], version: 1,
})
const CONNECTIONS = [
  connection('c-1', 'auto-i-dat Garage Nord', 'Garage Nord AG', 'auto_i_dat', 'production', 'connected'),
  connection('c-2', 'AutoScout24 Inserate', 'Garage Nord AG', 'autoscout24', 'production', 'connected'),
  connection('c-3', 'auto-i-dat Test', 'Auto Muster GmbH', 'auto_i_dat', 'sandbox', 'error'),
]

async function serve(page: Page) {
  await serveStaffSession(page)
  // Registered after the session's: answered first. A one-row read is the «Alle» tab's count; a search reads
  // the one connection it matches, so «Alle 3» stays above the searched grid's «1 von 1».
  await page.route('**/v1/integrations/connections?**', (route) => {
    const params = new URL(route.request().url()).searchParams
    const rows = params.get('limit') === '1' ? CONNECTIONS.slice(0, 1) : params.get('q') ? CONNECTIONS.slice(1, 2) : CONNECTIONS
    return route.fulfill({ json: { items: rows, nextCursor: null, total: params.get('q') ? 1 : CONNECTIONS.length, totalIsEstimate: false } })
  })
  await page.route('**/v1/integrations/providers', (route) => route.fulfill({ json: { items: [] } }))
}

async function shot(page: Page, name: string) {
  if (process.env.KAN1207_SHOTS) await page.screenshot({ path: `${process.env.KAN1207_SHOTS}/${name}.png` })
}

for (const width of [1440, 1600]) {
  test(`/platform/providers at ${width} px: one tab «Alle» with every connection's count, the search on the tabs' line`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 })
    await serve(page)
    await page.goto('/platform/providers')
    await expect(page.getByText('auto-i-dat Garage Nord').first()).toBeVisible()
    await expect(page.getByRole('button', { name: /^Alle, 3\b/ })).toBeVisible()
    await expect(page.locator('[data-views-trigger-label]')).toHaveCount(0)
    const tab = (await page.locator('[data-view-tab="all"]').boundingBox())!
    const search = (await page.locator('[data-grid-toolbar] input').first().boundingBox())!
    expect(search.y).toBeLessThan(tab.y + tab.height)
    await page.locator('[data-grid-toolbar] input').first().blur()
    await shot(page, `kan1207-integrations-${width}`)
  })
}

test('/platform/providers: a search narrows the grid, «Alle» keeps counting every connection', async ({ page }) => {
  await page.setViewportSize({ width: 1600, height: 900 })
  await serve(page)
  await page.goto('/platform/providers?connectionsQ=AutoScout')
  await expect(page.getByText('AutoScout24 Inserate').first()).toBeVisible()
  await expect(page.getByText('auto-i-dat Garage Nord')).toHaveCount(0)
  await expect(page.getByRole('button', { name: /^Alle, 3\b/ })).toBeVisible()
  await page.locator('[data-grid-toolbar] input').first().blur()
  await shot(page, 'kan1207-integrations-search-1600')
})
