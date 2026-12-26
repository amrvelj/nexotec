import { expect, type Locator, type Page } from '@playwright/test'
import { serveStaffSession, test } from './fixtures'

// KAN-1378: the block «Einlösung» in a real browser. Worked by keyboard, the focus stays on what was
// pressed: a control disabled for its save loses it, which jsdom does not show. And its insurance row
// stands on one line, the field with the hint icon too. Every write takes a moment, as a server's does.

const WRITE_MS = 250

const CONTRACT = {
  id: 'k1', contractNumber: 'C-000001', offerNumber: null, status: 'confirmed', version: 4, contactId: 'cust-1', contactLabel: 'Ursula Vogt',
  vehicleSource: 'stock', vehicleLabel: 'Seat Leon', grossPrice: '32000.00', payable: '32000.00', financing: 'leasing', isInvoiceable: true,
  isLegacy: false, signedAt: '2026-12-09T09:00:00Z', containers: [], createdAt: '2026-12-01T08:00:00Z', updatedAt: '2026-12-01T08:00:00Z',
}
const point = (code: string, over: object = {}) => ({
  code, state: 'open', optional: false, date: null, insurer: null, plateKind: null, previousDocumentReceived: false, expired: false,
  closedAt: null, closedByLabel: null, version: 0, ...over,
})
type Point = ReturnType<typeof point>

async function openRegistration(page: Page) {
  let registration = {
    contractId: 'k1', mode: 'garage', keeperContactId: 'cust-9' as string | null, keeperLabel: 'Nora Keller' as string | null, remark: null,
    vehicleKnown: true, paper: 'cancelled_registration', open: true, version: 0, updatedAt: null,
    points: ['insurance', 'papers_in', 'plates', 'code_178', 'new_registration_doc'].map((code) => point(code)),
  }
  const sent: string[] = []
  const pause = () => new Promise((resolve) => setTimeout(resolve, WRITE_MS))
  await serveStaffSession(page, { writableCapabilities: ['sales_offers', 'sales_contracts'] })
  await page.route('**/v1/contacts/cust-1', (route) =>
    route.fulfill({ json: { id: 'cust-1', contactNumber: 'K-1', firstName: 'Ursula', lastName: 'Vogt', lifecycleStatus: 'active', address: null } }),
  )
  await page.route('**/v1/sales/contracts/k1', (route) => route.fulfill({ json: CONTRACT }))
  await page.route('**/v1/sales/contracts/k1/handover', (route) =>
    route.fulfill({ json: { contractId: 'k1', deliveryDate: null, deliveryTime: null, deliveryTentative: false, version: 0, depositAgreed: false } }),
  )
  await page.route('**/v1/sales/contracts/k1/registration**', async (route) => {
    const request = route.request()
    if (request.method() === 'GET') return route.fulfill({ json: registration })
    await pause()
    const code = /points\/(\w+)$/.exec(new URL(request.url()).pathname)?.[1]
    const before = code ? (registration.points.find((p) => p.code === code) ?? point(code)) : registration
    const body = request.postDataJSON() as Record<string, unknown>
    sent.push(`${code ?? 'registration'} ${JSON.stringify(body)}`)
    if (request.headers()['if-match'] !== String(before.version)) {
      return route.fulfill({ status: 409, json: { error: { code: 'conflict', message: 'stale', details: { currentVersion: before.version } } } })
    }
    const after = { ...before, ...body, version: before.version + 1 }
    if (!code) registration = after as typeof registration
    else {
      const listed = registration.points.some((p) => p.code === code)
      const points = listed ? registration.points.map((p) => (p.code === code ? (after as Point) : p)) : [...registration.points, after as Point]
      registration = { ...registration, points }
    }
    return route.fulfill({ json: registration })
  })
  await page.goto('/sales/contracts/k1')
  await expect(page.getByTestId('handover-registration').getByRole('radiogroup').first()).toBeVisible()
  return { block: page.getByTestId('handover-registration'), sent }
}

/** While the save is on its way and after its answer. */
async function keepsTheFocus(page: Page, control: Locator, answered: () => Promise<void>) {
  await page.waitForTimeout(WRITE_MS / 2)
  await expect(control).toBeFocused({ timeout: 1 })
  await answered()
  await expect(control).toBeFocused()
}

test('ticking and choosing by keyboard keeps the focus, and a second press is not lost', async ({ page }) => {
  const { block, sent } = await openRegistration(page)
  const tick = block.getByRole('checkbox', { name: 'Code 178 eingetragen' })
  await tick.focus()
  await page.keyboard.press('Space')
  await keepsTheFocus(page, tick, async () => {
    await page.keyboard.press('Space')
    await expect.poll(() => sent).toEqual(['code_178 {"state":"done"}', 'code_178 {"state":"open"}'])
  })
  await page.waitForTimeout(WRITE_MS)
  await expect(tick).not.toBeChecked()

  const mode = (name: string) => block.getByRole('radio', { name })
  await mode('Garage löst ein').focus()
  await page.keyboard.press('ArrowDown')
  await expect(mode('Kunde löst selbst ein')).toBeFocused()
  await page.keyboard.press('ArrowDown')
  await keepsTheFocus(page, mode('Ohne Einlösung'), async () => {
    await expect.poll(() => sent.slice(2)).toEqual(['registration {"mode":"buyer"}', 'registration {"mode":"none"}'])
  })
  await page.waitForTimeout(WRITE_MS)
  await expect(mode('Ohne Einlösung')).toBeChecked()
  await expect(block.getByRole('alert')).toHaveCount(0)
})

test('a button gives the focus back after its save, or to what took its place', async ({ page }) => {
  const { block, sent } = await openRegistration(page)
  const press = async (name: string) => {
    const before = sent.length
    await block.getByRole('button', { name }).focus()
    await page.keyboard.press('Enter')
    await expect.poll(() => sent.length).toBe(before + 1)
  }
  await block.getByLabel('Versicherung', { exact: true }).fill('AXA')
  await press('Speichern: Versicherungsnachweis')
  await expect(block.getByRole('button', { name: 'Speichern: Versicherungsnachweis' })).toBeFocused()
  await press('Entfällt: Code 178 eingetragen')
  await expect(block.getByRole('button', { name: 'Zurücknehmen: Code 178 eingetragen' })).toBeFocused()
  await press('MFK hinzufügen')
  await expect(block.getByRole('checkbox', { name: 'MFK' })).toBeFocused()
  await press('Käufer ist Halter')
  await expect(block.getByRole('button', { name: 'Halter wählen' })).toBeFocused()
})

test('the insurance row stands on one line, hint icon or not', async ({ page }) => {
  const { block } = await openRegistration(page)
  const bottom = async (control: Locator) => {
    const box = (await control.boundingBox())!
    return box.y + box.height
  }
  const row = block.getByTestId('registration-point-insurance')
  const insurer = await bottom(row.getByLabel('Versicherung', { exact: true }))
  expect(Math.abs((await bottom(row.getByLabel('Datum des Nachweises'))) - insurer)).toBeLessThan(1)
  expect(Math.abs((await bottom(row.getByRole('button', { name: /^Speichern/ }))) - insurer)).toBeLessThan(1)
})
