// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, screen, waitFor } from '@testing-library/react'
import i18n from '../../../../i18n'
import { installFakeBackend, status } from '../../../../test/fakeBackend'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { ApiError } from '../../../../api/client'
import { BlockingConditionBanner } from './BlockingConditionBanner'
import { CarPurchaseInPlace } from './CarPurchaseInPlace'
import { confirmConfiguration, pickSupplier, SUPPLIER, supplierSearchRoute, fillTakeOver } from '../../../../test/purchaseSupplier'
import { needsSupplierRole, sellerRolesForType } from './supplierContact'
import type { ContactRole } from '../../../../api/types'
import { configurationRead } from '../../../vehicle/test/configuratorFixtures'

// KAN-358 — the purchase date drives the Wagenbuch and the fiktiver
// Vorsteuerabzug booking date. It was pre-filled with the UTC day, so a
// purchase recorded at 00:30 Swiss time proposed yesterday.

const ORIGINAL_TZ = process.env.TZ

beforeEach(() => {
  process.env.TZ = 'Europe/Zurich'
  vi.useFakeTimers({ toFake: ['Date'] })
  installFakeBackend([supplierSearchRoute()])
})
afterEach(() => {
  cleanup()
  vi.useRealTimers()
  if (ORIGINAL_TZ === undefined) delete process.env.TZ
  else process.env.TZ = ORIGINAL_TZ
})

function purchaseDateField(): HTMLInputElement {
  return screen.getByLabelText(i18n.t('stockDetail.purchase.fields.purchaseDate'), { exact: false }) as HTMLInputElement
}

describe('CarPurchaseInPlace — the default purchase date (KAN-358)', () => {
  it('is the Swiss calendar day at 00:30 in summer, not the UTC day before', () => {
    // 2026-10-14T22:30Z is 00:30 on 15 October in Zurich (CEST, UTC+2).
    vi.setSystemTime(new Date('2026-10-14T22:30:00Z'))
    renderWithProviders(<CarPurchaseInPlace stockItemId="item-1" onClose={() => {}} onSubmit={async () => {}} />)

    expect(purchaseDateField().value).toBe('15.10.2026')
  })

  it('is the Swiss calendar day at 00:30 in winter', () => {
    // 2026-12-31T23:30Z is 00:30 on 1 January 2027 in Zurich (CET, UTC+1).
    vi.setSystemTime(new Date('2026-12-31T23:30:00Z'))
    renderWithProviders(<CarPurchaseInPlace stockItemId="item-1" onClose={() => {}} onSubmit={async () => {}} />)

    expect(purchaseDateField().value).toBe('01.01.2027')
  })
})

// KAN-437 — since KAN-376 a sales user reaches a stock item's detail and can
// open «Einkauf erfassen», which their role may not write (KAN-430). The 403
// is said in the UI language, never as the API's English text.
describe('CarPurchaseInPlace — a refusal in the UI language (KAN-437)', () => {
  afterEach(async () => {
    await i18n.changeLanguage('de')
  })

  it('says a refused purchase in Italian, never in the API\'s English text', async () => {
    await i18n.changeLanguage('it')
    const refused = new ApiError(403, 'forbidden', "Not permitted to write 'stock_acquisition'.", null)
    renderWithProviders(<CarPurchaseInPlace stockItemId="item-1" onClose={() => {}} onSubmit={() => Promise.reject(refused)} />)

    const field = (key: string) => screen.getByRole('textbox', { name: (n) => n.startsWith(i18n.t(key)) })
    await pickSupplier()
    fillTakeOver()
    fireEvent.change(field('stockDetail.purchase.fields.purchasePrice'), { target: { value: '18000' } })
    fireEvent.click(screen.getByRole('button', { name: i18n.t('stockDetail.purchase.inPlace.book') }))

    expect((await screen.findByRole('alert')).textContent).toBe(i18n.t('apiRefusal.forbidden'))
    expect(screen.queryByText(/Not permitted/)).not.toBeInTheDocument()
  })
})

// KAN-446 (ADR-045, FR-V-04) — a pipeline item is bought with its VIN: the
// dialog asks for it, holds the booking back without it, sends it, and says a
// refused VIN in the UI language.
describe('CarPurchaseInPlace — a pipeline item is bought with its VIN (KAN-446)', () => {
  afterEach(async () => {
    await i18n.changeLanguage('de')
  })

  const field = (key: string) => screen.getByRole('textbox', { name: (n) => n.startsWith(i18n.t(key)) })
  const fillPurchase = async () => {
    await pickSupplier()
    fillTakeOver()
    fireEvent.change(field('stockDetail.purchase.fields.purchasePrice'), { target: { value: '8000' } })
  }
  const submitButton = () => screen.getByRole('button', { name: i18n.t('stockDetail.purchase.inPlace.book') })

  it('an empty form submits, names the VIN, supplier and price, and sends nothing (KAN-847)', async () => {
    const onSubmit = vi.fn().mockResolvedValue(undefined)
    renderWithProviders(<CarPurchaseInPlace stockItemId="item-1" requiresVin onClose={() => {}} onSubmit={onSubmit} />)

    expect(submitButton()).toBeEnabled()
    fireEvent.click(submitButton())

    for (const key of ['vin', 'supplier', 'purchasePrice']) {
      expect(await screen.findByText(i18n.t(`stockDetail.purchase.missing.${key}`))).toBeInTheDocument()
    }
    expect(onSubmit).not.toHaveBeenCalled()
  })

  it('asks for no VIN for an item already in stock', () => {
    renderWithProviders(<CarPurchaseInPlace stockItemId="item-1" onClose={() => {}} onSubmit={async () => {}} />)

    expect(screen.queryByRole('textbox', { name: (n) => n.startsWith(i18n.t('stockDetail.purchase.fields.vin')) })).toBeNull()
  })

  it('holds the booking back until the VIN is entered, then sends it', async () => {
    const onSubmit = vi.fn().mockResolvedValue(undefined)
    renderWithProviders(<CarPurchaseInPlace stockItemId="item-1" requiresVin onClose={() => {}} onSubmit={onSubmit} />)

    await fillPurchase()
    // KAN-847: the submit is never held back; without the VIN it says so and sends nothing.
    fireEvent.click(submitButton())
    expect(await screen.findByText(i18n.t('stockDetail.purchase.missing.vin'))).toBeInTheDocument()
    expect(onSubmit).not.toHaveBeenCalled()

    fireEvent.change(field('stockDetail.purchase.fields.vin'), { target: { value: ' WVWZZZ1KZAW004461 ' } })
    expect(screen.queryByText(i18n.t('stockDetail.purchase.missing.vin'))).toBeNull()
    fireEvent.click(submitButton())

    await vi.waitFor(() => expect(onSubmit).toHaveBeenCalledTimes(1))
    expect(onSubmit.mock.calls[0][0]).toMatchObject({ supplierContactId: SUPPLIER.id, purchasePrice: '8000', vin: 'WVWZZZ1KZAW004461' })
  })

  it.each([
    ['purchase_requires_vin', {}, 'apiRefusal.reasons.purchase_requires_vin', {}],
    // KAN-1693: the Betrieb has no VAT rate yet — said, and what was typed stays.
    ['purchase_requires_vat_rate', { stockItemId: 'item-1' }, 'apiRefusal.reasons.purchase_requires_vat_rate', {}],
    ['vin_already_in_stock', { stockNumber: 'S-000042' }, 'apiRefusal.reasons.vin_already_in_stock', { stockNumber: 'S-000042' }],
  ])('says a %s refusal in French', async (reason, extra, key, params) => {
    await i18n.changeLanguage('fr')
    const status = reason === 'vin_already_in_stock' || reason === 'purchase_requires_vat_rate' ? 409 : 422
    const refused = new ApiError(status, 'refused', 'English text for logs only.', { reason, ...extra })
    renderWithProviders(<CarPurchaseInPlace stockItemId="item-1" requiresVin onClose={() => {}} onSubmit={() => Promise.reject(refused)} />)

    await fillPurchase()
    fireEvent.change(field('stockDetail.purchase.fields.vin'), { target: { value: 'WVWZZZ1KZAW004461' } })
    fireEvent.click(submitButton())

    expect((await screen.findByRole('alert')).textContent).toBe(i18n.t(key, params))
    expect(screen.queryByText(/English text/)).not.toBeInTheDocument()
    expect(field('stockDetail.purchase.fields.purchasePrice')).toHaveValue("CHF 8'000")
  })
  // KAN-535: a pre-1981 car is bought under its chassis number; what its
  // configuration lacks is said in the UI language. KAN-920: the dialog sends
  // a chassis number only as its configuration's own, first registered
  // before 1981 — the server judges the rest.
  it.each([
    ['chassis_number_requires_configuration', 'apiRefusal.reasons.chassis_number_requires_configuration'],
    ['chassis_number_requires_make', 'apiRefusal.reasons.chassis_number_requires_make'],
    ['chassis_number_requires_pre_1981_registration', 'common.chassisNumberNeedsPre1981'],
  ])('says a %s refusal of a chassis number in Italian', async (reason, key) => {
    await i18n.changeLanguage('it')
    const refused = new ApiError(422, 'unprocessable_entity', 'English text for logs only.', { field: 'vin', reason })
    const onSubmit = vi.fn().mockRejectedValue(refused)
    installFakeBackend([
      supplierSearchRoute(),
      { method: 'GET', match: /^\/configurations\/cfg-1$/, handler: () => configurationRead({ vin: '1130101234567', firstRegistrationDate: '1975-04-01' }) },
    ])
    renderWithProviders(<CarPurchaseInPlace stockItemId="item-1" requiresVin configurationId="cfg-1" onClose={() => {}} onSubmit={onSubmit} />)

    await vi.waitFor(() => expect((field('stockDetail.purchase.fields.vin') as HTMLInputElement).value).toBe('1130101234567'))
    await fillPurchase()
    await confirmConfiguration()
    fireEvent.click(submitButton())

    expect((await screen.findByRole('alert')).textContent).toBe(i18n.t(key))
    expect(onSubmit.mock.calls[0][0]).toMatchObject({ vin: '1130101234567' })
    expect(screen.queryByText(/English text/)).not.toBeInTheDocument()
  })
  it('names a VIN the API would refuse (KAN-351) by its rule — the route\'s schema 422 on `vin` — not as «some entries are invalid»', async () => {
    await i18n.changeLanguage('fr')
    // What POST …/purchase answers for `WVWZZZ1KZAW00446O` (NormalisedVin refuses it first).
    const refused = new ApiError(422, 'unprocessable_entity', 'Request validation failed.', {
      errors: [{ type: 'value_error', loc: ['body', 'vin'], msg: 'Value error, not a VIN' }],
    })
    renderWithProviders(<CarPurchaseInPlace stockItemId="item-1" requiresVin onClose={() => {}} onSubmit={() => Promise.reject(refused)} />)

    await fillPurchase()
    fireEvent.change(field('stockDetail.purchase.fields.vin'), { target: { value: 'WVWZZZ1KZAW004461' } })
    fireEvent.click(submitButton())

    expect((await screen.findByRole('alert')).textContent).toBe(i18n.t('common.invalidVin'))
  })
})

// KAN-920 — «ABC» raised no message and «-500» silently became CHF 0.00. The
// dialog checks the VIN and the price as the server does, with a message at
// the field, and sends nothing until they hold.
describe('CarPurchaseInPlace — the VIN and the price are checked at the field (KAN-920)', () => {
  const field = (key: string) => screen.getByRole('textbox', { name: (n) => n.startsWith(i18n.t(key)) })
  const submitButton = () => screen.getByRole('button', { name: i18n.t('stockDetail.purchase.inPlace.book') })

  it.each(['ABC', 'WVWZZZ1KZAW00446O', '1130101234567'])('says at the field that %s is no VIN and sends nothing', async (typed) => {
    const onSubmit = vi.fn().mockResolvedValue(undefined)
    renderWithProviders(<CarPurchaseInPlace stockItemId="item-1" requiresVin onClose={() => {}} onSubmit={onSubmit} />)

    await pickSupplier()

    fillTakeOver()
    fireEvent.change(field('stockDetail.purchase.fields.purchasePrice'), { target: { value: '8000' } })
    fireEvent.change(field('stockDetail.purchase.fields.vin'), { target: { value: typed } })
    fireEvent.click(submitButton())

    expect(await screen.findByText(i18n.t('stockDetail.purchase.invalid.vin'))).toBeInTheDocument()
    expect(onSubmit).not.toHaveBeenCalled()
  })

  it.each(['-500', '0'])('says at the field that a price of %s is not above zero, keeps it as typed and sends nothing', async (typed) => {
    const onSubmit = vi.fn().mockResolvedValue(undefined)
    renderWithProviders(<CarPurchaseInPlace stockItemId="item-1" onClose={() => {}} onSubmit={onSubmit} />)

    await pickSupplier()

    fillTakeOver()
    const price = field('stockDetail.purchase.fields.purchasePrice') as HTMLInputElement
    fireEvent.change(price, { target: { value: typed } })
    fireEvent.blur(price)
    fireEvent.click(submitButton())

    expect(await screen.findByText(i18n.t('stockDetail.purchase.invalid.purchasePrice'))).toBeInTheDocument()
    // Before KAN-920 the field's `min={0}` clamped «-500» to CHF 0.00 on blur.
    if (typed === '-500') expect(price.value).toContain('500')
    expect(onSubmit).not.toHaveBeenCalled()
  })

  it('sends the «Nebenkosten» as a decimal string, and none when left empty', async () => {
    const onSubmit = vi.fn().mockResolvedValue(undefined)
    renderWithProviders(<CarPurchaseInPlace stockItemId="item-1" onClose={() => {}} onSubmit={onSubmit} />)

    await pickSupplier()

    fillTakeOver()
    fireEvent.change(field('stockDetail.purchase.fields.purchasePrice'), { target: { value: '8000' } })
    fireEvent.change(field('stockDetail.purchase.fields.additionalCosts'), { target: { value: '650' } })
    fireEvent.click(submitButton())

    await vi.waitFor(() => expect(onSubmit).toHaveBeenCalledTimes(1))
    expect(onSubmit.mock.calls[0][0]).toMatchObject({ purchasePrice: '8000', additionalCosts: '650' })
  })

  it('refuses negative «Nebenkosten» at the field', async () => {
    const onSubmit = vi.fn().mockResolvedValue(undefined)
    renderWithProviders(<CarPurchaseInPlace stockItemId="item-1" onClose={() => {}} onSubmit={onSubmit} />)

    await pickSupplier()

    fillTakeOver()
    fireEvent.change(field('stockDetail.purchase.fields.purchasePrice'), { target: { value: '8000' } })
    fireEvent.change(field('stockDetail.purchase.fields.additionalCosts'), { target: { value: '-50' } })
    fireEvent.click(submitButton())

    expect(await screen.findByText(i18n.t('stockDetail.purchase.invalid.additionalCosts'))).toBeInTheDocument()
    expect(onSubmit).not.toHaveBeenCalled()
  })
})

// KAN-1669 — the purchase price is typed without VAT, the «Nebenkosten» with it: the field says so.
describe('CarPurchaseInPlace — the «Nebenkosten» are typed with VAT (KAN-1669)', () => {
  afterEach(async () => {
    await i18n.changeLanguage('de')
  })

  it.each([
    ['de', 'Geben Sie den Betrag inkl. MWST ein.'],
    ['fr', 'Saisissez le montant TVA incluse.'],
    ['it', "Inserisca l'importo IVA inclusa."],
    ['en', 'Enter the amount incl. VAT.'],
  ])('says it in the hint in %s', async (language, sentence) => {
    await i18n.changeLanguage(language)
    renderWithProviders(<CarPurchaseInPlace stockItemId="item-1" onClose={() => {}} onSubmit={async () => {}} />)

    const costs = screen.getByRole('textbox', { name: (n) => n.startsWith(i18n.t('stockDetail.purchase.fields.additionalCosts')) })
    expect(costs).toHaveAccessibleDescription(expect.stringContaining(sentence))
  })
})

// KAN-920 (Anto, 2026-12-03, Q1) — a purchase price more than 3× or less than
// ⅓ of the list price (with none: outside CHF 500 – 1'000'000) is asked
// about; the dealer can always save it.
describe('CarPurchaseInPlace — an implausible price asks for confirmation (KAN-920)', () => {
  const field = (key: string) => screen.getByRole('textbox', { name: (n) => n.startsWith(i18n.t(key)) })
  const submitButton = () => screen.getByRole('button', { name: i18n.t('stockDetail.purchase.inPlace.book') })

  it('asks about a price far above the list price; «Zurück» sends nothing, «Trotzdem speichern» sends it', async () => {
    const onSubmit = vi.fn().mockResolvedValue(undefined)
    renderWithProviders(<CarPurchaseInPlace stockItemId="item-1" listPrice="25000.00" onClose={() => {}} onSubmit={onSubmit} />)

    await pickSupplier()

    fillTakeOver()
    fireEvent.change(field('stockDetail.purchase.fields.purchasePrice'), { target: { value: '5490055900' } })
    fireEvent.click(submitButton())

    const question = await screen.findByTestId('price-check')
    expect(question.textContent).toBe(
      i18n.t('stockDetail.priceCheck.farFrom.listPrice', { price: "CHF 5'490'055'900.00", reference: "CHF 25'000.00" }),
    )
    fireEvent.click(screen.getByRole('button', { name: i18n.t('stockDetail.priceCheck.back') }))
    await vi.waitFor(() => expect(screen.queryByTestId('price-check')).toBeNull())
    expect(onSubmit).not.toHaveBeenCalled()

    fireEvent.click(submitButton())
    await screen.findByTestId('price-check')
    fireEvent.click(screen.getByRole('button', { name: i18n.t('stockDetail.priceCheck.confirm') }))
    await vi.waitFor(() => expect(onSubmit).toHaveBeenCalledTimes(1))
    expect(onSubmit.mock.calls[0][0]).toMatchObject({ purchasePrice: '5490055900' })
  })

  it('without a list price, asks about a price below CHF 500', async () => {
    renderWithProviders(<CarPurchaseInPlace stockItemId="item-1" onClose={() => {}} onSubmit={async () => {}} />)

    await pickSupplier()

    fillTakeOver()
    fireEvent.change(field('stockDetail.purchase.fields.purchasePrice'), { target: { value: '120' } })
    fireEvent.click(submitButton())

    expect((await screen.findByTestId('price-check')).textContent).toBe(
      i18n.t('stockDetail.priceCheck.outsideRange', { price: 'CHF 120.00', floor: 'CHF 500.00', ceiling: "CHF 1'000'000.00" }),
    )
  })

  it('asks nothing about a price within a third and three times the list price', async () => {
    const onSubmit = vi.fn().mockResolvedValue(undefined)
    renderWithProviders(<CarPurchaseInPlace stockItemId="item-1" listPrice="25000.00" onClose={() => {}} onSubmit={onSubmit} />)

    await pickSupplier()

    fillTakeOver()
    fireEvent.change(field('stockDetail.purchase.fields.purchasePrice'), { target: { value: '9000' } })
    fireEvent.click(submitButton())

    await vi.waitFor(() => expect(onSubmit).toHaveBeenCalledTimes(1))
    expect(screen.queryByTestId('price-check')).toBeNull()
  })
})

// KAN-920 — the supplier picker opened with «Keine Treffer» before anything was typed.
describe('CarPurchaseInPlace — the supplier picker asks for a search term first (KAN-920)', () => {
  it('says «Suchbegriff eingeben», not «Keine Treffer», before a search', async () => {
    renderWithProviders(<CarPurchaseInPlace stockItemId="item-1" onClose={() => {}} onSubmit={async () => {}} />)

    fireEvent.click(screen.getByRole('button', { name: i18n.t('stockDetail.purchase.supplier.search') }))

    expect(await screen.findByText(i18n.t('common.typeToSearch'))).toBeInTheDocument()
    expect(screen.queryByText(i18n.t('common.noMatches'))).toBeNull()
  })
})

// KAN-437 — a blocking condition's sentence comes from the API in German
// only; the banner says it from the marketplace field, in the UI language.
describe('BlockingConditionBanner — in the UI language (KAN-437)', () => {
  afterEach(async () => {
    await i18n.changeLanguage('de')
  })

  it('says each condition in French, keeping the marketplace field name, never the API\'s German sentence', async () => {
    await i18n.changeLanguage('fr')
    renderWithProviders(
      <BlockingConditionBanner
        conditions={[
          { field: 'Preis', message: 'Kein Effektivpreis hinterlegt.' },
          { field: 'NeuesFeld', message: 'Etwas fehlt.' },
        ]}
      />,
    )

    expect(screen.getByText('Preis')).toBeInTheDocument()
    expect(screen.getByText(i18n.t('stockDetail.publishing.blockingCondition.Preis'), { exact: false })).toBeInTheDocument()
    expect(screen.getByText(i18n.t('stockDetail.publishing.blockingCondition.other'), { exact: false })).toBeInTheDocument()
    expect(screen.queryByText(/Kein Effektivpreis/)).not.toBeInTheDocument()
    expect(screen.queryByText(/Etwas fehlt/)).not.toBeInTheDocument()
  })
})

// KAN-465 (PRD-Stock: supplier = reference + label; Anto, 2026-11-21, option
// A) — the supplier is a contact picked with the contact search, never typed.
describe('CarPurchaseInPlace — the supplier is a contact picked by search (KAN-465)', () => {
  const field = (key: string) => screen.getByRole('textbox', { name: (n) => n.startsWith(i18n.t(key)) })
  const submitButton = () => screen.getByRole('button', { name: i18n.t('stockDetail.purchase.inPlace.book') })
  const vatBox = () => screen.getByRole('checkbox', { name: i18n.t('stockDetail.purchase.fields.supplierIsVatRegistered') }) as HTMLInputElement

  it('has no free-text supplier field: it searches contacts and sends the picked contact', async () => {
    const backend = installFakeBackend([supplierSearchRoute()])
    const onSubmit = vi.fn().mockResolvedValue(undefined)
    renderWithProviders(<CarPurchaseInPlace stockItemId="item-1" onClose={() => {}} onSubmit={onSubmit} />)

    expect(screen.queryByRole('textbox', { name: (n) => n === i18n.t('stockDetail.purchase.fields.supplierName') })).toBeNull()
    fireEvent.change(field('stockDetail.purchase.fields.purchasePrice'), { target: { value: '8000' } })
    // KAN-847: without a supplier the submit says so and sends nothing.
    fireEvent.click(submitButton())
    expect(await screen.findByText(i18n.t('stockDetail.purchase.missing.supplier'))).toBeInTheDocument()
    expect(onSubmit).not.toHaveBeenCalled()

    await pickSupplier()

    fillTakeOver()
    const search = backend.calls.find((call) => call.pathname === '/contacts' && call.method === 'GET')
    expect(search?.params.get('q')).toBe('Muster')
    expect(screen.getByTestId('purchase-supplier').textContent).toContain('Hans Muster')
    fireEvent.click(submitButton())

    await vi.waitFor(() => expect(onSubmit).toHaveBeenCalledTimes(1))
    expect(onSubmit.mock.calls[0][0]).toMatchObject({ supplierContactId: SUPPLIER.id, supplierIsVatRegistered: false })
    expect(onSubmit.mock.calls[0][0]).not.toHaveProperty('supplierName')
  })

  it('prefills «MWST-pflichtig» from a contact whose VAT status is confirmed, and says an override', async () => {
    const amag = { ...SUPPLIER, id: 'c-amag', contactNumber: 'K-0466', contactType: 'business' as const, companyName: 'AMAG', firstName: null, lastName: null, vatRegistered: true, vatStatusConfirmed: true }
    installFakeBackend([supplierSearchRoute([amag])])
    renderWithProviders(<CarPurchaseInPlace stockItemId="item-1" onClose={() => {}} onSubmit={async () => {}} />)

    fireEvent.click(screen.getByRole('button', { name: i18n.t('stockDetail.purchase.supplier.search') }))
    fireEvent.change(await screen.findByRole('textbox', { name: i18n.t('stockDetail.purchase.supplier.search') }), { target: { value: 'AMAG' } })
    fireEvent.click(await screen.findByRole('option', { name: /K-0466/ }, { timeout: 3000 }))

    expect(vatBox().checked).toBe(true)
    expect(screen.getByText(i18n.t('stockDetail.purchase.supplier.vatFromContact'))).toBeInTheDocument()
    fireEvent.click(vatBox())
    expect(screen.getByText(i18n.t('stockDetail.purchase.supplier.vatOverridden'))).toBeInTheDocument()
  })

  it('gives a picked business without the supplier role the role before booking', async () => {
    const customerOnly = { ...SUPPLIER, contactType: 'business' as const, companyName: 'Garage Zwei AG', firstName: null, lastName: 'Zwei', roles: ['customer' as const], version: 3 }
    const backend = installFakeBackend([
      supplierSearchRoute([customerOnly]),
      { method: 'PATCH', match: /^\/contacts\/[^/]+$/, handler: () => ({ ...customerOnly, roles: ['customer', 'supplier'], version: 4 }) },
    ])
    const onSubmit = vi.fn().mockResolvedValue(undefined)
    renderWithProviders(<CarPurchaseInPlace stockItemId="item-1" onClose={() => {}} onSubmit={onSubmit} />)

    await pickSupplier(customerOnly)

    fillTakeOver()
    expect(screen.getByText(i18n.t('stockDetail.purchase.supplier.roleWillBeAdded'))).toBeInTheDocument()
    fireEvent.change(field('stockDetail.purchase.fields.purchasePrice'), { target: { value: '8000' } })
    fireEvent.click(submitButton())

    await vi.waitFor(() => expect(onSubmit).toHaveBeenCalledTimes(1))
    const [patch] = backend.calls.filter((call) => call.method === 'PATCH')
    expect(patch.pathname).toBe(`/contacts/${SUPPLIER.id}`)
    expect(patch.body).toEqual({ roles: ['customer', 'supplier'] })
    expect(patch.headers.get('If-Match')).toBe('3')
  })

  it('says a refused role in the UI language, re-reads a stale contact and retries with its new version', async () => {
    const customerOnly = { ...SUPPLIER, contactType: 'business' as const, companyName: 'Garage Zwei AG', firstName: null, lastName: 'Zwei', roles: ['customer' as const], version: 3 }
    let patches = 0
    const backend = installFakeBackend([
      supplierSearchRoute([customerOnly]),
      { method: 'GET', match: /^\/contacts\/[^/]+$/, handler: () => ({ ...customerOnly, version: 5 }) },
      {
        method: 'PATCH',
        match: /^\/contacts\/[^/]+$/,
        handler: () => {
          patches += 1
          if (patches === 1) return status(409, { error: { code: 'conflict', message: 'stale', details: { currentVersion: 5 } } })
          return { ...customerOnly, roles: ['customer', 'supplier'], version: 6 }
        },
      },
    ])
    const onSubmit = vi.fn().mockResolvedValue(undefined)
    renderWithProviders(<CarPurchaseInPlace stockItemId="item-1" onClose={() => {}} onSubmit={onSubmit} />)

    await pickSupplier(customerOnly)

    fillTakeOver()
    fireEvent.change(field('stockDetail.purchase.fields.purchasePrice'), { target: { value: '8000' } })
    fireEvent.click(submitButton())
    expect((await screen.findByRole('alert')).textContent).toBe(i18n.t('apiRefusal.staleVersion'))
    expect(onSubmit).not.toHaveBeenCalled()

    await vi.waitFor(() => expect(submitButton()).toBeEnabled())
    fireEvent.click(submitButton())
    await vi.waitFor(() => expect(onSubmit).toHaveBeenCalledTimes(1))
    expect(backend.calls.filter((call) => call.method === 'PATCH').map((call) => call.headers.get('If-Match'))).toEqual(['3', '5'])
  })

  it('starts an unconfirmed business unticked, whatever the contact picked before said', async () => {
    const confirmed = { ...SUPPLIER, id: 'c-1', contactNumber: 'K-0001', lastName: 'Eins', vatRegistered: true, vatStatusConfirmed: true }
    const unknown = { ...SUPPLIER, id: 'c-2', contactNumber: 'K-0002', contactType: 'business' as const, companyName: 'Zwei AG', firstName: null, lastName: 'Zwei' }
    installFakeBackend([supplierSearchRoute([confirmed, unknown])])
    renderWithProviders(<CarPurchaseInPlace stockItemId="item-1" onClose={() => {}} onSubmit={async () => {}} />)

    await pickSupplier(confirmed)

    fillTakeOver()
    expect(vatBox().checked).toBe(true)
    fireEvent.click(screen.getByRole('button', { name: i18n.t('stockDetail.purchase.supplier.change') }))
    await pickSupplier(unknown)
    fillTakeOver()
    expect(vatBox().checked).toBe(false)
    expect(screen.getByText(i18n.t('stockDetail.purchase.supplier.vatUnknown'))).toBeInTheDocument()
  })

  it('prefills «MWST-pflichtig» from an unconfirmed «yes» and says it is unconfirmed (KAN-1066)', async () => {
    // Staging, 7.12.2026: «Test Lieferant AG» created as MwSt-pflichtig, status not confirmed.
    const created = { ...SUPPLIER, id: 'c-1066', contactNumber: 'K-0005', contactType: 'business' as const, companyName: 'Test Lieferant AG', firstName: null, lastName: null, vatRegistered: true, vatStatusConfirmed: false }
    installFakeBackend([supplierSearchRoute([created])])
    renderWithProviders(<CarPurchaseInPlace stockItemId="item-1" onClose={() => {}} onSubmit={async () => {}} />)

    await pickSupplier(created)

    fillTakeOver()

    expect(vatBox().checked).toBe(true)
    expect(screen.getByText(i18n.t('stockDetail.purchase.supplier.vatFromContactUnconfirmed'))).toBeInTheDocument()
    fireEvent.click(vatBox())
    expect(screen.getByText(i18n.t('stockDetail.purchase.supplier.vatOverridden'))).toBeInTheDocument()
  })

  it('keeps the plain note for an unconfirmed private person, who is not VAT-registered (KAN-1066)', async () => {
    const person = { ...SUPPLIER, id: 'c-person', contactNumber: 'K-0006', contactType: 'individual' as const, vatRegistered: false, vatStatusConfirmed: false }
    installFakeBackend([supplierSearchRoute([person])])
    renderWithProviders(<CarPurchaseInPlace stockItemId="item-1" onClose={() => {}} onSubmit={async () => {}} />)

    await pickSupplier(person)

    fillTakeOver()

    expect(vatBox().checked).toBe(false)
    expect(screen.getByText(i18n.t('stockDetail.purchase.supplier.vatFromContact'))).toBeInTheDocument()
    expect(screen.queryByText(i18n.t('stockDetail.purchase.supplier.vatFromContactUnconfirmed'))).toBeNull()
  })

  it("preselects the trade-in's contact as the supplier, which the user can change (KAN-820)", async () => {
    installFakeBackend([{ method: 'GET', match: /^\/contacts\/c-trade$/, handler: () => ({ ...SUPPLIER, id: 'c-trade', firstName: 'Anna', lastName: 'Keller' }) }])
    renderWithProviders(<CarPurchaseInPlace stockItemId="item-1" preselectedSupplierId="c-trade" preselectedFromTradeIn onClose={() => {}} onSubmit={async () => {}} />)

    await waitFor(() => expect(screen.getByTestId('purchase-supplier').textContent).toContain('Anna Keller'))
    fireEvent.click(screen.getByRole('button', { name: i18n.t('stockDetail.purchase.supplier.change') }))
    // «Ändern» is not undone by the preselection; the contact stays offered with one click.
    const offer = await screen.findByRole('button', { name: i18n.t('stockDetail.purchase.supplier.useTradeInContact', { name: 'Anna Keller (privat)' }) })
    expect(screen.queryByTestId('purchase-supplier')).toBeNull()
    fireEvent.click(offer)
    expect(screen.getByTestId('purchase-supplier').textContent).toContain('Anna Keller')
  })

  it("preselects an ordered car's supplier (KAN-1265 PR 9a-2), with no «übernehmen» after «Ändern»", async () => {
    installFakeBackend([{ method: 'GET', match: /^\/contacts\/c-amag$/, handler: () => ({ ...SUPPLIER, id: 'c-amag', contactType: 'business', companyName: 'AMAG Import AG' }) }])
    renderWithProviders(<CarPurchaseInPlace stockItemId="item-1" preselectedSupplierId="c-amag" onClose={() => {}} onSubmit={async () => {}} />)

    await waitFor(() => expect(screen.getByTestId('purchase-supplier').textContent).toContain('AMAG Import AG'))
    fireEvent.click(screen.getByRole('button', { name: i18n.t('stockDetail.purchase.supplier.change') }))
    expect(await screen.findByRole('button', { name: i18n.t('stockDetail.purchase.supplier.search') })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: (n) => n.includes('AMAG Import AG') })).toBeNull()
  })

  it('preselects nothing on a car that is not a trade-in (the picker contract)', async () => {
    installFakeBackend([])
    renderWithProviders(<CarPurchaseInPlace stockItemId="item-1" onClose={() => {}} onSubmit={async () => {}} />)

    expect(await screen.findByRole('button', { name: i18n.t('stockDetail.purchase.supplier.search') })).toBeInTheDocument()
    expect(screen.queryByTestId('purchase-supplier')).toBeNull()
  })
})

// KAN-1262 (ADR-380 (4); Anto, 2026-12-10): a private seller in a normal
// purchase stays a plain contact — never given, never offered the supplier role.
describe('CarPurchaseInPlace — a private seller stays a plain contact (KAN-1262)', () => {
  const submitButton = () => screen.getByRole('button', { name: i18n.t('stockDetail.purchase.inPlace.book') })
  const priceField = () =>
    screen.getByRole('textbox', { name: (n) => n.startsWith(i18n.t('stockDetail.purchase.fields.purchasePrice')) })

  it.each([
    ['no role', [] as ContactRole[]],
    ['the customer role', ['customer'] as ContactRole[]],
  ])('books a private seller with %s as he is: no role is given, none is announced', async (_, roles) => {
    const graf = { ...SUPPLIER, id: 'c-graf', contactNumber: 'K-1262', firstName: 'Peter', lastName: 'Graf', roles }
    const backend = installFakeBackend([supplierSearchRoute([graf])])
    const onSubmit = vi.fn().mockResolvedValue(undefined)
    renderWithProviders(<CarPurchaseInPlace stockItemId="item-1" onClose={() => {}} onSubmit={onSubmit} />)

    await pickSupplier(graf)

    fillTakeOver()
    expect(screen.getByTestId('purchase-supplier').textContent).toContain(
      i18n.t('stockDetail.purchase.supplier.privateLabel', { name: 'Peter Graf' }),
    )
    expect(screen.queryByText(i18n.t('stockDetail.purchase.supplier.roleWillBeAdded'))).toBeNull()
    fireEvent.change(priceField(), { target: { value: '8000' } })
    fireEvent.click(submitButton())

    await vi.waitFor(() => expect(onSubmit).toHaveBeenCalledTimes(1))
    expect(onSubmit.mock.calls[0][0]).toMatchObject({ supplierContactId: 'c-graf' })
    expect(backend.calls.filter((call) => call.method === 'PATCH')).toEqual([])
  })

  it('names a private person «(privat)» in the search, a business by its name alone', async () => {
    const graf = { ...SUPPLIER, id: 'c-graf', contactNumber: 'K-1262', firstName: 'Peter', lastName: 'Graf', roles: [] }
    const aarau = { ...SUPPLIER, id: 'c-aarau', contactNumber: 'K-1263', contactType: 'business' as const, companyName: 'Auto Zentrum Aarau AG', firstName: null, lastName: 'Graf' }
    installFakeBackend([supplierSearchRoute([aarau, graf])])
    renderWithProviders(<CarPurchaseInPlace stockItemId="item-1" onClose={() => {}} onSubmit={async () => {}} />)

    fireEvent.click(screen.getByRole('button', { name: i18n.t('stockDetail.purchase.supplier.search') }))
    fireEvent.change(await screen.findByRole('textbox', { name: i18n.t('stockDetail.purchase.supplier.search') }), { target: { value: 'Graf' } })

    expect((await screen.findByRole('option', { name: /K-1262/ }, { timeout: 3000 })).textContent).toContain('Peter Graf (privat)')
    const business = screen.getByRole('option', { name: /K-1263/ })
    expect(business.textContent).toContain('Auto Zentrum Aarau AG')
    expect(business.textContent).not.toContain('(privat)')
  })

  it("gives no role to a private trade-in contact, preselected as the seller (KAN-820 unchanged otherwise)", async () => {
    const anna = { ...SUPPLIER, id: 'c-trade', firstName: 'Anna', lastName: 'Keller', roles: ['customer' as const] }
    const backend = installFakeBackend([{ method: 'GET', match: /^\/contacts\/c-trade$/, handler: () => anna }])
    const onSubmit = vi.fn().mockResolvedValue(undefined)
    renderWithProviders(<CarPurchaseInPlace stockItemId="item-1" preselectedSupplierId="c-trade" preselectedFromTradeIn onClose={() => {}} onSubmit={onSubmit} />)

    await waitFor(() => expect(screen.getByTestId('purchase-supplier').textContent).toContain('Anna Keller (privat)'))
    fillTakeOver()
    fireEvent.change(priceField(), { target: { value: '8000' } })
    fireEvent.click(submitButton())

    await vi.waitFor(() => expect(onSubmit).toHaveBeenCalledTimes(1))
    expect(onSubmit.mock.calls[0][0]).toMatchObject({ supplierContactId: 'c-trade' })
    expect(backend.calls.filter((call) => call.method === 'PATCH')).toEqual([])
  })

  it('presets the inline create by type: «Lieferant» for a business, no role for a private person', () => {
    expect(sellerRolesForType('business')).toEqual(['supplier'])
    expect(sellerRolesForType('individual')).toEqual([])
    expect(needsSupplierRole({ contactType: 'business', roles: ['customer'] })).toBe(true)
    expect(needsSupplierRole({ contactType: 'business', roles: ['supplier'] })).toBe(false)
    expect(needsSupplierRole({ contactType: 'individual', roles: [] })).toBe(false)
  })

  it('«(privat)» is said in every language', async () => {
    for (const lng of ['de', 'fr', 'it', 'en']) {
      await i18n.loadLanguages(lng)
      const label = i18n.getFixedT(lng)('stockDetail.purchase.supplier.privateLabel', { name: 'Peter Graf' })
      expect(label).toMatch(/^Peter Graf \(.+\)$/)
    }
  })
})

// KAN-1261 (ADR-380 (3); Anto, 2026-12-10): from a supplier who charges VAT the
// price is typed without VAT, so the field says which number it wants, and the
// label follows «Lieferant ist MWST-pflichtig» at once — in the board's words
// since KAN-1265 PR 10.
describe('CarPurchaseInPlace — the price says whether it is with or without VAT (KAN-1261)', () => {
  afterEach(async () => {
    await i18n.changeLanguage('de')
  })

  const priceLabelled = (key: string) =>
    screen.queryByRole('textbox', { name: (n) => n.startsWith(i18n.t(`stockDetail.purchase.fields.${key}`)) })
  // The price field's label as drawn, without the required mark: the board's labels share a start.
  const priceLabel = () =>
    (document.querySelector('input[data-purchase-field="purchasePrice"]') as HTMLInputElement).labels![0].textContent!.replace(/\s*\*\s*$/, '')
  const label = (key: string) => i18n.t(`stockDetail.purchase.fields.${key}`)
  const tick = () => screen.getByRole('checkbox', { name: (n) => n.startsWith(i18n.t('stockDetail.purchase.fields.supplierIsVatRegistered')) })

  // KAN-1265 PR 10 (ruling v): the board's words — «Einkaufspreis» while no seller is known, then
  // which number it is: without VAT from a VAT seller, «Verkäufer ohne MWST» otherwise.
  it.each(['de', 'fr', 'it', 'en'])('says the board\'s label, following the seller and the tick, back and forth (%s)', async (lng) => {
    await i18n.changeLanguage(lng)
    renderWithProviders(<CarPurchaseInPlace stockItemId="item-1" onClose={() => {}} onSubmit={async () => {}} />)

    expect(priceLabel()).toBe(label('purchasePrice'))
    fireEvent.click(tick())
    expect(priceLabel()).toBe(label('purchasePrice'))
    fireEvent.click(tick())

    await pickSupplier()

    fillTakeOver()
    expect(priceLabel()).toBe(label('purchasePriceFromNonVatSeller'))
    fireEvent.click(tick())
    expect(priceLabel()).toBe(label('purchasePriceFromVatSeller'))
    fireEvent.click(tick())
    expect(priceLabel()).toBe(label('purchasePriceFromNonVatSeller'))
  })

  it('says «laut Rechnung» on a used car from a VAT seller, and a trade-in\'s «Eintauschpreis»', async () => {
    renderWithProviders(<CarPurchaseInPlace stockItemId="item-1" used onClose={() => {}} onSubmit={async () => {}} />)
    await pickSupplier()
    fillTakeOver()
    fireEvent.click(tick())
    expect(priceLabel()).toBe('Einkaufspreis laut Rechnung, ohne MWST')
    cleanup()

    renderWithProviders(<CarPurchaseInPlace stockItemId="item-1" used tradeIn onClose={() => {}} onSubmit={async () => {}} />)
    expect(priceLabel()).toBe('Eintauschpreis')
    await pickSupplier()
    fillTakeOver()
    expect(priceLabel()).toBe('Eintauschpreis')
    fireEvent.click(tick())
    expect(priceLabel()).toBe('Eintauschpreis exkl. MWST')
  })

  it('sends the number as typed with the tick on: the net price is the purchase price', async () => {
    const onSubmit = vi.fn().mockResolvedValue(undefined)
    renderWithProviders(<CarPurchaseInPlace stockItemId="item-1" onClose={() => {}} onSubmit={onSubmit} />)
    await pickSupplier()
    fillTakeOver()
    const tick = screen.getByRole('checkbox', { name: (n) => n.startsWith(i18n.t('stockDetail.purchase.fields.supplierIsVatRegistered')) })
    if (!(tick as HTMLInputElement).checked) fireEvent.click(tick)
    fireEvent.change(priceLabelled('purchasePriceFromVatSeller')!, { target: { value: '18500' } })
    fireEvent.click(screen.getByRole('button', { name: i18n.t('stockDetail.purchase.inPlace.book') }))

    await waitFor(() => expect(onSubmit).toHaveBeenCalled())
    expect(onSubmit.mock.calls[0][0]).toMatchObject({ supplierIsVatRegistered: true, purchasePrice: '18500' })
  })
})
