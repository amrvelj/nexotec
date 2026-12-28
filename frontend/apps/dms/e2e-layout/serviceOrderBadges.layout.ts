import { expect, type Locator } from '@playwright/test'
import { summary } from '../src/modules/aftersales/test/serviceOrderFixtures'
import { serveStaffSession, test } from './fixtures'

// KAN-1246 (hand run of slice 1 on staging, 2026-12-19): at 1440 × 900 the workshop order list (D1)
// cut the badge «Kontrolle nicht bestanden» to «Kontrolle nicht b», and «VIN fehlt» sat at the
// right edge. Here, in a real browser: every badge of a row is whole, never cut. Since KAN-1651 a
// default column of lower rank leaves when the window is too narrow; ticked in «Ansicht» it is there
// again, and reached by scrolling sideways (ui-grid.md).

const ROWS = [
  summary({ id: 'order-1', orderNumber: 'SA-2026-00001', qualityCheckFailed: true, vinMissing: true, carStillHere: true, state: 'cancelled' }),
]

test.use({ viewport: { width: 1440, height: 900 } })

/** Shown, and the cell around the badge is at least as wide as the badge itself. */
async function expectWhole(badge: Locator, text: string) {
  await badge.scrollIntoViewIfNeeded()
  await expect(badge).toBeVisible()
  const cut = await badge.evaluate((el) => {
    const cell = el.closest('[role="cell"]') ?? el.parentElement!
    const badgeBox = el.getBoundingClientRect()
    const cellBox = cell.getBoundingClientRect()
    return badgeBox.right > cellBox.right + 0.5 || badgeBox.left < cellBox.left - 0.5
  })
  expect(cut, `«${text}» is cut by its cell`).toBe(false)
}

test('every badge of the workshop order list is whole at 1440 px', async ({ page }) => {
  await serveStaffSession(page)
  await page.route('**/v1/service-orders?**', (route) => route.fulfill({ json: { items: ROWS, nextCursor: null, total: 1, totalIsEstimate: false } }))
  await page.goto('/aftersales')
  const row = page.getByRole('row').filter({ hasText: 'SA-2026-00001' })
  await expectWhole(row.getByText('Fahrzeug steht noch bei uns', { exact: true }), 'Fahrzeug steht noch bei uns')
  await page.getByRole('button', { name: 'Ansicht', exact: true }).click()
  for (const [column, text] of [['Kontrolle', 'Kontrolle nicht bestanden'], ['VIN fehlt', 'VIN fehlt']] as const) {
    await page.getByRole('checkbox', { name: new RegExp(`^${column}`) }).click()
    await expectWhole(row.getByText(text, { exact: true }), text)
  }
  if (process.env.KAN1246_SCREENSHOT) {
    await page.evaluate(() => document.querySelector('[data-dg-scroll], .dg-scroll')?.scrollTo({ left: 0 }))
    await page.screenshot({ path: process.env.KAN1246_SCREENSHOT })
  }
})
