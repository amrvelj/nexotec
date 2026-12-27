import { expect, type Locator, type Page } from '@playwright/test'
import { serveStaffSession, test } from './fixtures'

// KAN-1331: a keyboard user works a deal without starting again at the top of the page. A browser
// drops the focus to the page when the focused button is disabled for its save or goes with what it
// did; jsdom keeps it there, so it is proved here. Every write takes a moment, as a server's does.

const WRITE_MS = 250
const pause = () => new Promise((resolve) => setTimeout(resolve, WRITE_MS))

const DEAL = {
  id: 'o1', offerNumber: 'O-000001', status: 'draft', version: 1, contactId: 'cust-1', contactLabel: 'Hans Muster',
  vehicleSource: 'manual', vehicleLabel: 'Opel Corsa', manualVehicleCondition: 'new', manualBasePrice: '18000.00',
  basePrice: '18000.00', listPrice: '18000.00', totalBeforeDiscount: '18000.00', grossPrice: '18000.00', payable: '11500.00',
  tradeInLabel: 'VW Polo', tradeInVin: 'WVWZZZ1KZAW133100', tradeInValue: '6500.00', tradeInVehicleId: null, tradeInValuationId: null,
  vehicleSnapshotFrozenAt: '2026-12-01T08:00:00Z', containers: [], createdAt: '2026-12-01T08:00:00Z', updatedAt: '2026-12-01T08:00:00Z',
}
const CONTACT = {
  id: 'cust-1', contactNumber: 'K-1001', contactType: 'individual', firstName: 'Hans', lastName: 'Muster', language: 'de',
  lifecycleStatus: 'active', address: null, roles: ['customer'], tags: [], version: 1, createdAt: '2026-12-01T08:00:00Z', updatedAt: '2026-12-01T08:00:00Z',
}

/** The focus, named as a screen reader names it; «page» when it fell to the page. */
const focused = (page: Page) =>
  page.evaluate(() => {
    const at = document.activeElement as HTMLElement | null
    if (!at || at === document.body) return 'page'
    return at.getAttribute('aria-label') ?? (at as HTMLInputElement).labels?.[0]?.textContent ?? at.textContent ?? at.tagName
  })
const holds = (page: Page, name: string) => expect.poll(() => focused(page)).toBe(name)
/** Pressed as a keyboard user does: the focus is on it, then the key. */
const press = async (control: Locator, key = 'Enter') => {
  await control.focus()
  await control.press(key)
}

async function serveOffer(page: Page) {
  let offer: Record<string, unknown> = { ...DEAL }
  let refusal: { status: number; json: unknown } | null = null
  const change = (over: Record<string, unknown>) => {
    offer = { ...offer, ...over, version: (offer.version as number) + 1 }
  }
  await serveStaffSession(page, { writableCapabilities: ['sales_offers', 'sales_contracts'] })
  await page.route('**/v1/contacts?**', (route) => route.fulfill({ json: { items: [CONTACT], nextCursor: null, total: 1 } }))
  await page.route('**/v1/contacts/cust-1', (route) => route.fulfill({ json: CONTACT }))
  await page.route('**/v1/sales/offers/o1', async (route) => {
    if (route.request().method() === 'PATCH') {
      await pause()
      const body = route.request().postDataJSON() as Record<string, unknown>
      change('contactId' in body ? { ...body, contactLabel: body.contactId ? 'Hans Muster' : null } : body)
    }
    await route.fulfill({ json: offer })
  })
  await page.route('**/v1/sales/offers/o1/trade-in', async (route) => {
    await pause()
    if (refusal) return route.fulfill(refusal)
    const gone = route.request().method() === 'DELETE'
    const body = gone ? null : (route.request().postDataJSON() as { vin: string; vehicleLabel: string; finalOffer: string })
    change({ tradeInVin: body?.vin ?? null, tradeInLabel: body?.vehicleLabel ?? null, tradeInValue: body?.finalOffer ?? null })
    return route.fulfill({ json: offer })
  })
  await page.route('**/v1/sales/offers/o1/documents', async (route) => {
    if (route.request().method() === 'GET') return route.fulfill({ json: { items: [], nextCursor: null } })
    await pause()
    return route.fulfill({ status: 201, json: { id: 'd1', version: 1, correspondenceLanguage: 'de' } })
  })
  await page.route('**/v1/sales/documents/d1/pdf', (route) => route.fulfill({ contentType: 'application/pdf', body: '%PDF-1.4\n%%EOF' }))
  await page.goto('/sales/offers/o1')
  await expect(page.getByRole('button', { name: 'Eintauschfahrzeug ändern' })).toBeVisible()
  return {
    refuseWith: (answer: typeof refusal) => {
      refusal = answer
    },
  }
}

test('the trade-in card keeps the focus: opened, cancelled, saved, refused, removed, added', async ({ page }) => {
  const server = await serveOffer(page)
  const card = page.locator('[data-offer-part="trade_in"]')
  const button = (name: string) => card.getByRole('button', { name, exact: true })

  await press(button('Eintauschfahrzeug ändern'))
  await holds(page, 'VIN')
  await press(button('Abbrechen'))
  await holds(page, 'Eintauschfahrzeug ändern')

  await press(button('Eintauschfahrzeug ändern'))
  await press(button('Speichern'))
  await holds(page, 'Eintauschfahrzeug ändern')

  // Refused, the form stays, and the focus with it: on the field named wrong, else on the button.
  await press(button('Eintauschfahrzeug ändern'))
  const reason = 'trade_in_chassis_number_requires_configuration'
  server.refuseWith({ status: 422, json: { error: { code: 'unprocessable_entity', message: 'no', details: { reason } } } })
  await press(button('Speichern'))
  await expect(card.locator('input[aria-invalid="true"]')).toBeVisible()
  await holds(page, 'VIN')
  server.refuseWith({ status: 500, json: { error: { code: 'internal_error', message: 'no' } } })
  await press(button('Speichern'))
  await expect(card.getByRole('alert')).toBeVisible()
  await holds(page, 'Speichern')
  server.refuseWith(null)
  await press(button('Abbrechen'))

  await press(button('Eintauschfahrzeug entfernen'))
  await press(page.getByRole('dialog').getByRole('button', { name: 'Entfernen' }))
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await expect(button('Eintauschfahrzeug entfernen')).toHaveCount(0)
  await expect.poll(() => card.evaluate((element) => element.contains(document.activeElement))).toBe(true)
  await press(button('Eintauschfahrzeug hinzufügen'))
  await holds(page, 'VIN')
})

test('the buyer’s card keeps the focus: its record closed, taken off, picked', async ({ page }) => {
  await serveOffer(page)
  const card = page.locator('[data-offer-part="contact"]')
  await press(card.getByRole('button', { name: 'Hans Muster' }))
  await expect(page.getByRole('dialog')).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await holds(page, 'Hans Muster')

  await press(card.getByRole('button', { name: 'Kontakt entfernen' }))
  await holds(page, 'Kontakt suchen')
  await page.keyboard.press('Enter')
  await page.getByRole('dialog').getByRole('textbox').fill('Muster')
  await page.getByRole('dialog').getByText('Hans Muster').click()
  await expect(card.getByRole('button', { name: 'Hans Muster' })).toBeVisible()
  await holds(page, 'Hans Muster')
})

test('«Offerte generieren» holds the focus from the opening to the review, and after «Neu erzeugen»', async ({ page }) => {
  await serveOffer(page)
  await press(page.getByRole('button', { name: 'Offerte generieren' }))
  const dialog = page.getByRole('dialog')
  const building = dialog.getByText(/^Das Dokument wird/)
  const confirm = dialog.getByRole('button', { name: 'Bestätigen', exact: true })
  /** In the dialog's content, not on its close button and not on the page behind it. */
  const inside = () => dialog.evaluate((element) => element.querySelector('[data-autofocus]')?.contains(document.activeElement) ?? false)
  await expect(building).toBeVisible()
  await expect.poll(inside).toBe(true)
  await expect(confirm).toBeVisible()
  expect(await inside()).toBe(true)
  // Never on «Bestätigen» by itself: a key still held down would send the offer unread (ADR-063).
  await expect(confirm).not.toBeFocused()

  await press(dialog.getByRole('button', { name: 'Neu erzeugen' }))
  await expect(building).toBeVisible()
  expect(await inside()).toBe(true)
  await expect(confirm).toBeVisible()
  expect(await inside()).toBe(true)
})
