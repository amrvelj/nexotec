import { expect, type Locator, type Page } from '@playwright/test'
import type { StockItemRead } from '../src/api/types'
import { serveStaffSession, test } from './fixtures'
import { openPendingContract } from './pendingContract'

// KAN-1679: a field's hint is a visually hidden, absolutely positioned text. On a form longer than the
// window it counted for the height of the browser page, and the wheel scrolled header, menu and form
// 567 px up over a white area. The app's scroll area holds it since KAN-1376 (`AppShell`'s positioned
// `<main>`, `shellScroll.layout.ts`); here on the form it was reported on, at that window, and on a second one.

test.use({ viewport: { width: 1440, height: 1000 } })

const ID = 'st-1679'
const CAR = {
  id: ID, stockNumber: 'S-001679', vehicleLabel: 'VW Golf 1.5 TSI', vin: 'WVWZZZ1KZAW010010', vehicleId: null, condition: 'used',
  conditionChangeTargets: [], lifecycleStatus: 'pipeline', reservationState: 'none', isInvoiceable: false, version: 4,
  createdAt: '2026-12-24T09:00:00Z', updatedAt: '2026-12-24T09:00:00Z', configurationId: null,
} as unknown as StockItemRead

/** «Einkauf erfassen» on the car's page. */
async function openPurchase(page: Page): Promise<void> {
  await serveStaffSession(page, { writableCapabilities: ['configurations', 'stock_items', 'stock_acquisition', 'marketplace_publishing'] })
  const car = `**/v1/inventory/stock-items/${ID}`
  await page.route(car, (route) => route.fulfill({ json: CAR }))
  await page.route(`${car}/media`, (route) => route.fulfill({ json: [] }))
  await page.route(`${car}/equipment`, (route) => route.fulfill({ json: { ausstattungCodes: [], extras: [], eigenschaften: [] } }))
  await page.goto(`/stock/${ID}`)
  await page.getByRole('button', { name: 'Einkauf erfassen' }).first().click()
}

const FORMS: { name: string; open: (page: Page) => Promise<unknown>; field: (page: Page) => Locator }[] = [
  { name: '«Einkauf erfassen»', open: openPurchase, field: (page) => page.getByRole('textbox', { name: /^Nebenkosten/ }) },
  { name: 'a pending contract', open: openPendingContract, field: (page) => page.getByTestId('deal-deposit').getByRole('textbox', { name: /^Anzahlung/ }) },
]

for (const { name, open, field } of FORMS) {
  test(`${name}: the browser page does not scroll, and the hint below the window is still the field's description`, async ({ page }) => {
    await open(page)
    const input = field(page)
    await expect(input).toBeAttached()
    const hint = page.locator('[data-field-hint-text]').last()
    const below = await hint.evaluate((element) => element.getBoundingClientRect().bottom - window.innerHeight)
    expect(below, 'the proof needs a hint below the window').toBeGreaterThan(0)

    expect(await page.evaluate(() => document.scrollingElement!.scrollHeight)).toBe(1000)
    await page.mouse.move(100, 500)
    await page.mouse.wheel(0, 3000)
    await page.mouse.move(900, 500)
    await page.mouse.wheel(0, 3000)
    await expect.poll(() => page.evaluate(() => document.querySelector('main')!.scrollTop)).toBeGreaterThan(0)
    expect(await page.evaluate(() => window.scrollY)).toBe(0)

    // The hint is read out as the field's description, and takes no room of the input's.
    await expect(input).toHaveAccessibleDescription(/\S/)
    await input.scrollIntoViewIfNeeded()
    const height = (visible: boolean) =>
      input.evaluate((element, shown) => {
        const text = element.closest('.mantine-InputWrapper-root')!.querySelector<HTMLElement>('.mantine-InputWrapper-description')!
        text.style.display = shown ? '' : 'none'
        return { top: element.getBoundingClientRect().top, field: element.closest('.mantine-InputWrapper-root')!.getBoundingClientRect().height }
      }, visible)
    expect(await height(true)).toEqual(await height(false))
  })
}
