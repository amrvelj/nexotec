// @vitest-environment jsdom
import { useEffect } from 'react'
import { afterEach, describe, expect, it } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { cleanup, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { ApiError } from '../../../api/client'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { ALL_ENTITLEMENTS, installFakeBackend, type FakeRoute } from '../../../test/fakeBackend'
import { confirmConfiguration, pickSupplier, SUPPLIER, supplierSearchRoute, fillTakeOver, TAKE_OVER_SENT } from '../../../test/purchaseSupplier'
import { contact } from '../../../test/fixtures'
import { CODED_REFERENCE_ROUTES, PICKED_CODED_VALUES, configurationRead } from '../../vehicle/test/configuratorFixtures'
import { OverlayContent, useOverlay } from '@nexotec/ui-kit'
import type { StockItemRead } from '../../../api/types'
import { StockDetailContent } from '../components/stock-detail/StockDetailContent'
import { stockOpenState } from '../components/stockRowMenu'
import { StockDetailPage } from './StockDetailPage'

// KAN-1265 PR 10 (ADR-380 (5), ADR-429; Anto, 24.12.2026, rulings v, w, x): «Einkauf erfassen» is
// on the car's own page, in place of its open points and tabs, the hero kept. Three tiles, two not
// usable yet; the act in the kit's process bar: «Abbrechen», what is still open, «Einkauf buchen».

const ID = 'st-1265-10'
const VIN = 'WVWZZZ1KZAW010010'
const NOW = '2026-12-24T09:00:00Z'
const PIPELINE: StockItemRead = {
  id: ID, stockNumber: 'S-001010', vehicleLabel: 'VW Golf 1.5 TSI', vin: null, vehicleId: null,
  condition: 'used', conditionChangeTargets: [], lifecycleStatus: 'pipeline', reservationState: 'none', bodyStyle: null, exteriorColour: null,
  odometerKm: null, firstRegistrationDate: null, basePrice: null, listPrice: null, effectivePrice: null,
  notionalInputTaxApplicable: null, notionalInputTaxRate: null, notionalInputTaxAmount: null,
  notionalInputTaxOverridden: false, purchasePrice: null, purchaseDate: null, purchaseInvoiceRef: null,
  supplierContactId: null, supplierLabel: null, supplierIsVatRegistered: null, orderDate: null, expectedDelivery: null,
  inStockAt: null, leftStockAt: null, notForListingAt: null, notForListingBy: null, notForListingByLabel: null, pipelineRef: null, locationId: null, locationLabel: null,
  valuationRefId: null, valuationRefSource: null, valuationRefAmount: null, valuationRefValuedAt: null,
  isInvoiceable: false, version: 4, createdAt: NOW, updatedAt: NOW, configurationId: null,
}
const BOUGHT: StockItemRead = {
  ...PIPELINE, vin: VIN, lifecycleStatus: 'in_stock', inStockAt: NOW, purchasePrice: '18000.00', purchaseDate: '2026-12-24',
  supplierContactId: SUPPLIER.id, supplierLabel: 'Hans Muster', supplierIsVatRegistered: false, version: 5,
}

const INVENTORY = ['configurations', 'stock_items', 'stock_acquisition', 'marketplace_publishing']

function install(item: StockItemRead, extra: FakeRoute[] = []) {
  const page = { items: [], nextCursor: null, total: 0, totalIsEstimate: false }
  let current = item
  const posts: { body: unknown; ifMatch: string | null }[] = []
  installFakeBackend([
    {
      method: 'GET',
      match: /\/auth\/me$/,
      handler: () => ({
        user: { id: 'u-1', firstName: 'Mia', lastName: 'Muster', email: 'mia@example.ch', accessRoles: ['inventory'], isDealerManager: false },
        activeDealership: { id: 'dealership-1', legalName: 'Test Motors AG' },
        memberships: [{ id: 'dealership-1', legalName: 'Test Motors AG' }],
        entitlements: ALL_ENTITLEMENTS,
        writableCapabilities: INVENTORY,
      }),
    },
    supplierSearchRoute(),
    ...extra,
    { method: 'GET', match: /\/reference-data\//, handler: () => ({ items: [], nextCursor: null }) },
    { method: 'GET', match: new RegExp(`^/inventory/stock-items/${ID}$`), handler: () => current },
    {
      method: 'POST',
      match: new RegExp(`^/inventory/stock-items/${ID}/purchase$`),
      handler: (req) => {
        posts.push({ body: req.body, ifMatch: req.headers.get('If-Match') })
        current = BOUGHT
        return current
      },
    },
    { method: 'GET', match: new RegExp(`^/inventory/stock-items/${ID}/ledger-entries$`), handler: () => ({ items: [] }) },
    { method: 'GET', match: new RegExp(`^/inventory/stock-items/${ID}/media$`), handler: () => [] },
    { method: 'GET', match: new RegExp(`^/inventory/stock-items/${ID}/history$`), handler: () => ({ items: [] }) },
    { method: 'GET', match: new RegExp(`^/inventory/stock-items/${ID}/equipment$`), handler: () => ({ ausstattungCodes: [], extras: [], eigenschaften: [] }) },
    {
      method: 'GET',
      match: new RegExp(`^/inventory/stock-items/${ID}/publishing/autoscout24$`),
      handler: () => ({
        id: 'pub-1', stockItemId: ID, channel: 'autoscout24', state: 'not_published', transmissionStatus: 'transmitted',
        lastPublishedAt: null, lastAttemptedAt: null, lastTransmissionError: null, blockingConditions: [], bemerkungen: null,
        haendlerbemerkungen: null, pdfDocumentRef: null, youtubeUrl: null, zusatztitel: null, zustandsbeschreibung: null, version: 1,
      }),
    },
    { method: 'GET', match: /^\/sales\/offers$/, handler: () => page },
    { method: 'GET', match: /^\/sales\/contracts$/, handler: () => page },
  ])
  return { posts }
}

function renderPage(routeState?: unknown) {
  renderWithProviders(
    <Routes>
      <Route path="/stock/:id" element={<StockDetailPage />} />
    </Routes>,
    { route: `/stock/${ID}`, routeState },
  )
}

// The car page as a deal opens it: a layer of the overlay stack (ADR-059).
function InOverlay() {
  const overlay = useOverlay()
  useEffect(() => {
    overlay.push({ key: 'stock', content: <OverlayContent><StockDetailContent stockItemId={ID} embedded /></OverlayContent> })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])
  return null
}

const t = (key: string, options?: Record<string, unknown>) => i18n.t(key, options)
const purchase = () => screen.queryByRole('region', { name: t('stockDetail.purchase.inPlace.title') })
const bookButton = () => screen.getByRole('button', { name: t('stockDetail.purchase.inPlace.book') })
const bar = () => document.querySelector('[data-process-bar]') as HTMLElement
const textbox = (key: string) => screen.getByRole('textbox', { name: (n) => n.startsWith(t(key)) }) as HTMLInputElement
const words = (...keys: string[]) => keys.map((key) => t(`stockDetail.purchase.inPlace.open.${key}`)).join(', ')

async function openFromOpenPoint(user: ReturnType<typeof userEvent.setup>) {
  const box = (await waitFor(() => {
    const found = document.querySelector('[data-open-points-box]')
    expect(found).not.toBeNull()
    return found
  })) as HTMLElement
  await user.click(await within(box).findByRole('button', { name: t('stockDetail.purchase.recordButton') }))
  return (await screen.findByRole('region', { name: t('stockDetail.purchase.inPlace.title') })) as HTMLElement
}

afterEach(async () => {
  cleanup()
  await i18n.changeLanguage('de')
})

describe('StockDetailPage — «Einkauf erfassen» on the car page (KAN-1265 PR 10)', () => {
  it('opens in place of the open points and the tabs, the hero kept, with its three tiles, each usable', async () => {
    const user = userEvent.setup()
    install(PIPELINE)
    renderPage()

    const region = await openFromOpenPoint(user)
    expect(screen.getByTestId('car-hero')).toBeInTheDocument()
    expect(document.querySelector('[data-open-points-box]')).toBeNull()
    expect(screen.queryByRole('tablist')).toBeNull()
    expect(region).toHaveTextContent(t('stockDetail.purchase.inPlace.partsHint'))

    const tiles = within(screen.getByRole('navigation', { name: t('stockDetail.purchase.inPlace.partsLabel') })).getAllByRole('button')
    expect(tiles.map((tile) => tile.getAttribute('aria-label'))).toEqual([
      `${t('stockDetail.purchase.inPlace.part.configuration')}: ${t('stockDetail.purchase.inPlace.part.open')}`,
      `${t('stockDetail.purchase.inPlace.part.technical')}: ${t('stockDetail.purchase.inPlace.part.open')}`,
      `${t('stockDetail.purchase.inPlace.part.purchase')}: ${t('stockDetail.purchase.inPlace.part.open')}`,
    ])
    expect(tiles.map((tile) => tile.getAttribute('aria-disabled'))).toEqual([null, null, null])
  })

  it('says what is still open, says it red on an early press and sends nothing, then books and goes back to the page', async () => {
    const user = userEvent.setup()
    const { posts } = install(PIPELINE)
    renderPage()
    await openFromOpenPoint(user)

    expect(bar()).toHaveTextContent(t('stockDetail.purchase.inPlace.stillOpen', { fields: words('vin', 'odometerKm', 'supplier', 'purchasePrice') }))
    await user.click(bookButton())
    expect(within(bar()).getByRole('alert')).toHaveTextContent(
      t('stockDetail.purchase.inPlace.missing', { fields: words('vin', 'odometerKm', 'supplier', 'purchasePrice') }),
    )
    // Beside each field too, and the first open one takes the focus.
    expect(screen.getByText(t('stockDetail.purchase.missing.vin'))).toBeInTheDocument()
    expect(textbox('stockDetail.purchase.fields.vin')).toHaveFocus()
    expect(posts).toHaveLength(0)

    await user.type(textbox('stockDetail.purchase.fields.vin'), 'ABC')
    expect(bar()).toHaveTextContent(words('vinInvalid', 'odometerKm', 'supplier', 'purchasePrice'))
    await user.clear(textbox('stockDetail.purchase.fields.vin'))
    await user.type(textbox('stockDetail.purchase.fields.vin'), VIN)
    await pickSupplier()
    fillTakeOver()
    await user.type(textbox('stockDetail.purchase.fields.purchasePrice'), '18000')
    expect(bar()).toHaveTextContent(t('stockDetail.purchase.inPlace.ready'))
    const tiles = screen.getByRole('navigation', { name: t('stockDetail.purchase.inPlace.partsLabel') })
    expect(within(tiles).getByRole('button', { name: (n) => n.startsWith(t('stockDetail.purchase.inPlace.part.purchase')) })).toHaveAttribute(
      'data-part-state',
      'done',
    )

    await user.click(bookButton())
    await waitFor(() => expect(posts).toHaveLength(1))
    expect(posts[0].ifMatch).toBe('4')
    expect(posts[0].body).toMatchObject({
      vin: VIN,
      supplierContactId: SUPPLIER.id,
      supplierIsVatRegistered: false,
      purchasePrice: '18000',
      ...TAKE_OVER_SENT,
    })
    await waitFor(() => expect(purchase()).toBeNull())
    expect(screen.getByRole('tablist')).toBeInTheDocument()
  })

  it('«Abbrechen» goes back at once with nothing typed, and asks first once something was', async () => {
    const user = userEvent.setup()
    install(PIPELINE)
    renderPage()

    await openFromOpenPoint(user)
    await user.click(within(bar()).getByRole('button', { name: t('common.cancel') }))
    expect(purchase()).toBeNull()
    expect(screen.getByRole('tablist')).toBeInTheDocument()

    await openFromOpenPoint(user)
    await user.type(textbox('stockDetail.purchase.fields.purchasePrice'), '18000')
    await user.click(within(bar()).getByRole('button', { name: t('common.cancel') }))
    const question = await screen.findByRole('dialog', { name: t('common.discardQuestion.title') })
    await user.click(within(question).getByRole('button', { name: t('common.discardQuestion.keep') }))
    expect(textbox('stockDetail.purchase.fields.purchasePrice').value).toContain("18'000")

    await user.click(within(bar()).getByRole('button', { name: t('common.cancel') }))
    await user.click(
      within(await screen.findByRole('dialog', { name: t('common.discardQuestion.title') })).getByRole('button', {
        name: t('common.discardQuestion.discard'),
      }),
    )
    await waitFor(() => expect(purchase()).toBeNull())
  })

  it('the row menu\'s «Einkauf erfassen» opens it too (the one menu the Stock list shares, ADR-061)', async () => {
    const user = userEvent.setup()
    install(PIPELINE)
    renderPage()

    await user.click(await screen.findByRole('button', { name: t('common.moreActions') }))
    await user.click(await screen.findByRole('menuitem', { name: (n) => n.startsWith(t('stockDetail.purchase.recordButton')) }))
    expect(await screen.findByRole('region', { name: t('stockDetail.purchase.inPlace.title') })).toBeInTheDocument()
  })

  it("prefills a trade-in's VIN from its contract, and asks for none on a car that kept its own (a stornoed purchase)", async () => {
    const user = userEvent.setup()
    const tradeIn: StockItemRead = { ...PIPELINE, pipelineRef: 'contract:k-1:trade_in', tradeInVin: VIN }
    install(tradeIn)
    renderPage()
    await openFromOpenPoint(user)
    await waitFor(() => expect(textbox('stockDetail.purchase.fields.vin').value).toBe(VIN))
    // A trade-in's price is its «Eintauschpreis» (ruling v).
    expect(screen.getByRole('textbox', { name: (n) => n.startsWith(t('stockDetail.purchase.fields.tradeInPrice')) })).toBeInTheDocument()
    cleanup()

    install({ ...tradeIn, vin: VIN, vehicleId: 'v-1' })
    renderPage()
    await openFromOpenPoint(user)
    expect(screen.queryByRole('textbox', { name: (n) => n.startsWith(t('stockDetail.purchase.fields.vin')) })).toBeNull()
  })

  // KAN-820, KAN-1265 PR 9a-2: the trade-in's contact, else the order's «Bestellt bei».
  it.each([
    ["the order's supplier", { orderedFromContactId: 'c-amag', orderedFromLabel: 'AMAG Import AG' }, 'AMAG Import AG'],
    ["the trade-in's contact before the order's", { orderedFromContactId: 'c-amag', tradeInContactId: 'c-trade', pipelineRef: 'contract:k-1:trade_in' }, 'Anna Keller'],
  ])('preselects %s', async (_, facts, name) => {
    const user = userEvent.setup()
    install({ ...PIPELINE, ...facts } as StockItemRead, [
      { method: 'GET', match: /^\/contacts\/c-amag$/, handler: () => ({ ...contact({ id: 'c-amag', contactNumber: 'K-1' }), contactType: 'business', companyName: 'AMAG Import AG' }) },
      { method: 'GET', match: /^\/contacts\/c-trade$/, handler: () => contact({ id: 'c-trade', contactNumber: 'K-2', firstName: 'Anna', lastName: 'Keller' }) },
    ])
    renderPage()
    await openFromOpenPoint(user)
    await waitFor(() => expect(screen.getByTestId('purchase-supplier').textContent).toContain(name))
  })

  it('beside a refused VIN offers «Konfiguration bearbeiten», but not on a car its signed contract reserves (KAN-510)', async () => {
    const user = userEvent.setup()
    const refusal: FakeRoute = {
      method: 'POST',
      match: new RegExp(`^/inventory/stock-items/${ID}/purchase$`),
      handler: () => {
        throw new ApiError(422, 'unprocessable_entity', 'refused', { field: 'vin', reason: 'configuration_vin_differs' })
      },
    }
    const configuration: FakeRoute = {
      method: 'GET',
      match: /^\/configurations\/cfg-1$/,
      handler: () => configurationRead({ source: 'manual', mode: 'record', catalogueVariantId: null, catalogueVariantLabel: null, ...PICKED_CODED_VALUES, vin: VIN }),
    }
    const book = async () => {
      await openFromOpenPoint(user)
      await waitFor(() => expect(textbox('stockDetail.purchase.fields.vin').value).toBe(VIN))
      await pickSupplier()
      fillTakeOver()
      await user.type(textbox('stockDetail.purchase.fields.purchasePrice'), '18000')
      await confirmConfiguration()
      await user.click(bookButton())
      return screen.findByRole('alert')
    }

    install({ ...PIPELINE, configurationId: 'cfg-1' }, [refusal, configuration, ...CODED_REFERENCE_ROUTES])
    renderPage()
    const alert = await book()
    expect(alert).toHaveTextContent(t('stockDetail.purchase.configurationVinDiffers'))
    expect(within(alert).getByRole('button', { name: t('stockDetail.configuration.edit') })).toBeInTheDocument()
    cleanup()

    install({ ...PIPELINE, configurationId: 'cfg-1', pipelineRef: 'contract:k-1:manual', reservationState: 'reserved' }, [refusal, configuration, ...CODED_REFERENCE_ROUTES])
    renderPage()
    const reservedAlert = await book()
    expect(reservedAlert).toHaveTextContent(t('stockDetail.purchase.configurationVinDiffers'))
    expect(within(reservedAlert).queryByRole('button', { name: t('stockDetail.configuration.edit') })).toBeNull()
  })

  it('opens from the Stock list\'s row menu (its router state), once', async () => {
    install(PIPELINE)
    renderPage(stockOpenState('recordPurchase'))
    expect(await screen.findByRole('region', { name: t('stockDetail.purchase.inPlace.title') })).toBeInTheDocument()
  })

  it('says a missing purchase date at its field, and an early press focuses the first open field, here the price', async () => {
    const user = userEvent.setup()
    const { posts } = install({ ...PIPELINE, vin: VIN, vehicleId: 'v-1' })
    renderPage()
    await openFromOpenPoint(user)
    await pickSupplier()
    fillTakeOver()
    const date = screen.getByLabelText((n) => n.startsWith(t('stockDetail.purchase.fields.purchaseDate'))) as HTMLInputElement
    await user.clear(date)
    await user.tab()
    expect(bar()).toHaveTextContent(words('purchasePrice', 'purchaseDate'))

    await user.click(bookButton())
    expect(screen.getByText(t('stockDetail.purchase.missing.purchaseDate'))).toBeInTheDocument()
    expect(textbox('stockDetail.purchase.fields.purchasePrice')).toHaveFocus()
    expect(posts).toHaveLength(0)
  })

  it('a purchase date that cannot be read is refused at its field and nothing is booked (KAN-1045)', async () => {
    const user = userEvent.setup()
    const { posts } = install({ ...PIPELINE, vin: VIN, vehicleId: 'v-1' })
    renderPage()
    await openFromOpenPoint(user)
    await pickSupplier()
    fillTakeOver()
    await user.type(textbox('stockDetail.purchase.fields.purchasePrice'), '18000')
    const date = screen.getByLabelText((n) => n.startsWith(t('stockDetail.purchase.fields.purchaseDate')))
    await user.clear(date)
    await user.type(date, '31.02.2026')
    await user.click(bookButton())
    expect(screen.getByText(t('common.dateInput.invalid'))).toBeInTheDocument()
    expect(date).toHaveFocus()
    expect(posts).toHaveLength(0)
  })

  it('keeps what was typed under the present mode and keeps the price card\'s draft under the purchase', async () => {
    const user = userEvent.setup()
    install(PIPELINE)
    renderPage()
    const box = (await waitFor(() => {
      const found = document.querySelector('[data-open-points-box]')
      expect(found).not.toBeNull()
      return found
    })) as HTMLElement
    await user.click(within(box).getByRole('button', { name: t('stockDetail.openPoints.noPrice.step') }))
    const priceField = () => screen.getByRole('textbox', { name: (n) => n.startsWith(t('stockDetail.priceInPlace.field')) }) as HTMLInputElement
    await user.type(priceField(), '25900')

    await openFromOpenPoint(user)
    expect(screen.queryByRole('textbox', { name: (n) => n.startsWith(t('stockDetail.priceInPlace.field')) })).toBeNull()
    await user.type(textbox('stockDetail.purchase.fields.purchasePrice'), '18000')

    await user.click(screen.getByRole('button', { name: t('common.moreActions') }))
    await user.click(await screen.findByRole('menuitem', { name: (n) => n.startsWith(t('stockDetail.present.action')) }))
    expect(purchase()).toBeNull()
    await user.click(await screen.findByRole('button', { name: t('stockDetail.present.exit') }))
    expect(textbox('stockDetail.purchase.fields.purchasePrice').value).toContain("18'000")

    await user.click(within(bar()).getByRole('button', { name: t('common.cancel') }))
    await user.click(
      within(await screen.findByRole('dialog', { name: t('common.discardQuestion.title') })).getByRole('button', {
        name: t('common.discardQuestion.discard'),
      }),
    )
    await waitFor(() => expect(purchase()).toBeNull())
    expect(priceField().value).toContain("25'900")
  })

  it('runs the header\'s «Konfiguration bearbeiten» at the click, over the purchase, and never again once it closes', async () => {
    const user = userEvent.setup()
    install({ ...PIPELINE, configurationId: 'cfg-1' }, [
      {
        method: 'GET',
        match: /^\/configurations\/cfg-1$/,
        handler: () => configurationRead({ source: 'manual', mode: 'record', catalogueVariantId: null, catalogueVariantLabel: null, ...PICKED_CODED_VALUES, vin: VIN }),
      },
      ...CODED_REFERENCE_ROUTES,
    ])
    renderPage()
    await openFromOpenPoint(user)

    await user.click(screen.getByRole('button', { name: t('common.moreActions') }))
    await user.click(await screen.findByRole('menuitem', { name: (n) => n.startsWith(t('stockDetail.configuration.edit')) }))
    await user.click(await screen.findByRole('button', { name: t('common.overlay.close') }))
    await waitFor(() => expect(screen.queryByRole('button', { name: t('common.overlay.close') })).toBeNull())
    expect(purchase()).not.toBeNull()

    await user.click(within(bar()).getByRole('button', { name: t('common.cancel') }))
    await waitFor(() => expect(purchase()).toBeNull())
    await new Promise((resolve) => setTimeout(resolve, 50))
    expect(screen.queryByRole('button', { name: t('common.overlay.close') })).toBeNull()
  })

  it('inside an overlay its ✕ asks «Eingaben verwerfen?» once something was typed (ADR-401)', async () => {
    const user = userEvent.setup()
    install(PIPELINE)
    renderWithProviders(<InOverlay />)
    await openFromOpenPoint(user)
    await user.type(textbox('stockDetail.purchase.fields.purchasePrice'), '18000')

    await user.click(screen.getByRole('button', { name: t('common.overlay.close') }))
    const question = await screen.findByRole('dialog', { name: t('common.discardQuestion.title') })
    await user.click(within(question).getByRole('button', { name: t('common.discardQuestion.keep') }))
    expect(textbox('stockDetail.purchase.fields.purchasePrice').value).toContain("18'000")

    await user.click(screen.getByRole('button', { name: t('common.overlay.close') }))
    await user.click(
      within(await screen.findByRole('dialog', { name: t('common.discardQuestion.title') })).getByRole('button', {
        name: t('common.discardQuestion.discard'),
      }),
    )
    await waitFor(() => expect(purchase()).toBeNull())
    expect(screen.queryByRole('button', { name: t('common.overlay.close') })).toBeNull()
  })

  it('a tick against the preselected seller\'s VAT status is typed too: «Abbrechen» asks first', async () => {
    const user = userEvent.setup()
    install({ ...PIPELINE, orderedFromContactId: 'c-amag' } as StockItemRead, [
      { method: 'GET', match: /^\/contacts\/c-amag$/, handler: () => ({ ...contact({ id: 'c-amag', contactNumber: 'K-1' }), contactType: 'business', companyName: 'AMAG Import AG' }) },
    ])
    renderPage()
    await openFromOpenPoint(user)
    await waitFor(() => expect(screen.getByTestId('purchase-supplier').textContent).toContain('AMAG Import AG'))
    await user.click(screen.getByRole('checkbox', { name: t('stockDetail.purchase.fields.supplierIsVatRegistered') }))
    await user.click(within(bar()).getByRole('button', { name: t('common.cancel') }))
    expect(await screen.findByRole('dialog', { name: t('common.discardQuestion.title') })).toBeInTheDocument()
  })

  it('takes the focus when it opens and gives it back when it closes: to the Details card\'s button, else the page', async () => {
    const user = userEvent.setup()
    install(PIPELINE)
    renderPage()

    await openFromOpenPoint(user)
    expect(screen.getByRole('heading', { name: t('stockDetail.purchase.inPlace.title') })).toHaveFocus()
    await user.click(within(bar()).getByRole('button', { name: t('common.cancel') }))
    await waitFor(() => expect(purchase()).toBeNull())
    // The open point's button was unmounted with the box: the focus goes to the page, never to nothing.
    await waitFor(() => expect(document.activeElement).not.toBe(document.body))

    await user.click(screen.getByRole('button', { name: t('stockDetail.purchase.title') }))
    const card = (await screen.findAllByRole('button', { name: t('stockDetail.purchase.recordButton') })).find((b) => !b.closest('[data-open-points-box]'))!
    await user.click(card)
    expect(await screen.findByRole('heading', { name: t('stockDetail.purchase.inPlace.title') })).toHaveFocus()
    await user.click(within(bar()).getByRole('button', { name: t('common.cancel') }))
    await waitFor(() => expect(card).toHaveFocus())
  })

  // KAN-1265 PR 14a: outside a purchase, the header's configuration action opens the tab its card is on.
  it('the header\'s «Konfiguration bearbeiten» on «Übersicht» opens «Technik & Ausstattung»', async () => {
    const user = userEvent.setup()
    install({ ...PIPELINE, configurationId: 'cfg-1' }, [
      {
        method: 'GET',
        match: /^\/configurations\/cfg-1$/,
        handler: () => configurationRead({ source: 'manual', mode: 'record', catalogueVariantId: null, catalogueVariantLabel: null, ...PICKED_CODED_VALUES, vin: VIN }),
      },
      ...CODED_REFERENCE_ROUTES,
    ])
    renderPage()
    expect(await screen.findByRole('tab', { name: t('stockDetail.tabs.details') })).toHaveAttribute('aria-selected', 'true')

    await user.click(screen.getByRole('button', { name: t('common.moreActions') }))
    await user.click(await screen.findByRole('menuitem', { name: (n) => n.startsWith(t('stockDetail.configuration.edit')) }))
    expect(await screen.findByRole('button', { name: t('common.overlay.close') })).toBeInTheDocument()
    expect(screen.getByRole('tab', { name: t('stockDetail.tabs.technical') })).toHaveAttribute('aria-selected', 'true')
  })

  it('a header action keeps the tab the user left open', async () => {
    const user = userEvent.setup()
    install({ ...PIPELINE, configurationId: 'cfg-1' }, [
      {
        method: 'GET',
        match: /^\/configurations\/cfg-1$/,
        handler: () => configurationRead({ source: 'manual', mode: 'record', catalogueVariantId: null, catalogueVariantLabel: null, ...PICKED_CODED_VALUES, vin: VIN }),
      },
      ...CODED_REFERENCE_ROUTES,
    ])
    renderPage()
    await user.click(await screen.findByRole('tab', { name: (n) => n.startsWith(t('stockDetail.tabs.publishing')) }))
    await openFromOpenPoint(user)
    await user.click(screen.getByRole('button', { name: t('common.moreActions') }))
    await user.click(await screen.findByRole('menuitem', { name: (n) => n.startsWith(t('stockDetail.configuration.edit')) }))
    await user.click(await screen.findByRole('button', { name: t('common.overlay.close') }))
    await user.click(within(bar()).getByRole('button', { name: t('common.cancel') }))
    await waitFor(() => expect(purchase()).toBeNull())
    expect(screen.getByRole('tab', { name: (n) => n.startsWith(t('stockDetail.tabs.publishing')) })).toHaveAttribute('aria-selected', 'true')
  })
})

// KAN-1265 PR 11 (Anto, 25.12.2026, rulings y, z, aa): the part «Konfiguration prüfen» — the configuration
// read-only with «Konfiguration ändern» (today's configurator), the VIN, and «Konfiguration stimmt», which a
// car with a configuration needs before it is booked; a car without one offers «Konfiguration zuordnen».
describe('StockDetailPage — the purchase\'s part «Konfiguration prüfen» (KAN-1265 PR 11)', () => {
  const ORDERED: StockItemRead = {
    ...PIPELINE,
    condition: 'new',
    configurationId: 'cfg-1',
    orderedFromLabel: 'AMAG Import AG',
    listPrice: '45000.00',
  }
  const factoryOrder: FakeRoute = {
    method: 'GET',
    match: /^\/configurations\/cfg-1$/,
    handler: () =>
      configurationRead({
        ...PICKED_CODED_VALUES,
        vin: null,
        exteriorColour: 'Mondsteingrau',
        priceLines: [
          { kind: 'exterior_colour', code: 'MG', label: 'Mondsteingrau', price: '850.00' },
          { kind: 'option', code: 'PAN', label: 'Panoramadach', price: '1200.00' },
        ],
      }),
  }
  const part = () => document.querySelector('[data-purchase-part="configuration"]') as HTMLElement
  const confirmButton = () => within(part()).getByRole('button', { name: t('stockDetail.purchase.inPlace.configuration.confirm') })
  const tile = (key: string) =>
    within(screen.getByRole('navigation', { name: t('stockDetail.purchase.inPlace.partsLabel') })).getByRole('button', {
      name: (n) => n.startsWith(t(`stockDetail.purchase.inPlace.part.${key}`)),
    })

  it('shows the configuration as ordered, asks for «Konfiguration stimmt» before booking, then books', async () => {
    const user = userEvent.setup()
    const { posts } = install(ORDERED, [factoryOrder, ...CODED_REFERENCE_ROUTES])
    renderPage()
    await openFromOpenPoint(user)

    await within(part()).findByTestId('purchase-configuration')
    expect(part()).toHaveTextContent(t('stockDetail.purchase.inPlace.configuration.intro.orderedFrom', { supplier: 'AMAG Import AG' }))
    expect(part()).toHaveTextContent('Mondsteingrau')
    expect(part()).toHaveTextContent('Panoramadach')
    expect(part()).toHaveTextContent(t('configurator.summary.listPriceInclVat', { price: "CHF 45'000.00" }))
    expect(within(part()).getByRole('button', { name: t('stockDetail.purchase.inPlace.configuration.change.open') })).toBeEnabled()
    expect(tile('configuration')).toHaveAttribute('aria-label', `${t('stockDetail.purchase.inPlace.part.configuration')}: ${t('stockDetail.purchase.inPlace.part.open')}`)
    expect(bar()).toHaveTextContent(words('vin', 'configuration', 'odometerKm', 'supplier', 'purchasePrice'))

    await user.type(textbox('stockDetail.purchase.fields.vin'), VIN)
    await pickSupplier()
    fillTakeOver()
    await user.type(textbox('stockDetail.purchase.fields.purchasePrice'), '18000')
    expect(bar()).toHaveTextContent(t('stockDetail.purchase.inPlace.stillOpen', { fields: words('configuration') }))
    await user.click(bookButton())
    // Said at the toggle, which takes the focus; nothing is sent.
    expect(within(part()).getByText(t('stockDetail.purchase.inPlace.configuration.missing'))).toBeInTheDocument()
    expect(confirmButton()).toHaveFocus()
    expect(posts).toHaveLength(0)

    await user.click(confirmButton())
    expect(confirmButton()).toHaveAttribute('aria-pressed', 'true')
    expect(tile('configuration')).toHaveAttribute(
      'aria-label',
      `${t('stockDetail.purchase.inPlace.part.configuration')}: ${t('stockDetail.purchase.inPlace.part.configurationConfirmed')}, ${t('stockDetail.purchase.inPlace.part.done')}`,
    )
    // Another VIN takes it back.
    await user.type(textbox('stockDetail.purchase.fields.vin'), '{backspace}1')
    expect(confirmButton()).toHaveAttribute('aria-pressed', 'false')
    await user.click(confirmButton())
    expect(bar()).toHaveTextContent(t('stockDetail.purchase.inPlace.ready'))

    await user.click(bookButton())
    await waitFor(() => expect(posts).toHaveLength(1))
    expect(posts[0].body).toMatchObject({ vin: `${VIN.slice(0, -1)}1`, supplierContactId: SUPPLIER.id })
  })

  it('the tile goes to the part, and «Konfiguration ändern» opens the configurator over the purchase', async () => {
    const user = userEvent.setup()
    install(ORDERED, [factoryOrder, ...CODED_REFERENCE_ROUTES])
    renderPage()
    await openFromOpenPoint(user)
    await within(part()).findByTestId('purchase-configuration')

    await user.click(tile('configuration'))
    expect(part()).toHaveFocus()
    await user.click(within(part()).getByRole('button', { name: t('stockDetail.purchase.inPlace.configuration.change.open') }))
    expect(await screen.findByRole('button', { name: t('configurator.save') })).toBeInTheDocument()
    expect(purchase()).not.toBeNull()
  })

  it('on a car its contract reserves, «Konfiguration ändern» is shown disabled with the reason, and the tick still asked', async () => {
    const user = userEvent.setup()
    install({ ...ORDERED, pipelineRef: 'contract:k-1:manual', reservationState: 'reserved' }, [factoryOrder, ...CODED_REFERENCE_ROUTES])
    renderPage()
    await openFromOpenPoint(user)
    await within(part()).findByTestId('purchase-configuration')

    expect(within(part()).getByRole('button', { name: t('stockDetail.purchase.inPlace.configuration.change.open') })).toBeDisabled()
    expect(part()).toHaveTextContent(t('stockDetail.configuration.reservedByContract'))
    expect(bar()).toHaveTextContent(words('vin', 'configuration', 'odometerKm', 'supplier', 'purchasePrice'))
  })

  it('a car without a configuration offers «Konfiguration zuordnen» and needs no tick', async () => {
    const user = userEvent.setup()
    install(PIPELINE)
    renderPage()
    await openFromOpenPoint(user)

    expect(part()).toHaveTextContent(t('stockDetail.purchase.inPlace.configuration.none'))
    expect(within(part()).getByRole('button', { name: t('stockDetail.configuration.attach') })).toBeInTheDocument()
    expect(within(part()).queryByRole('button', { name: t('stockDetail.purchase.inPlace.configuration.confirm') })).toBeNull()
    await user.type(textbox('stockDetail.purchase.fields.vin'), VIN)
    expect(tile('configuration')).toHaveAttribute(
      'aria-label',
      `${t('stockDetail.purchase.inPlace.part.configuration')}: ${t('stockDetail.purchase.inPlace.part.configurationNone')}, ${t('stockDetail.purchase.inPlace.part.done')}`,
    )
  })
})
