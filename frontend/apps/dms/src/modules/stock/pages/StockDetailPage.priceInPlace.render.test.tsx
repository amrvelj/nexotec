// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { cleanup, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { ALL_ENTITLEMENTS, installFakeBackend, status, type FakeHandler, type FakeRoute } from '../../../test/fakeBackend'
import type { PublishingRead, StockItemRead } from '../../../api/types'
import { StockDetailPage } from './StockDetailPage'
import { MARGIN_PREVIEW_DEBOUNCE_MS } from '../components/stock-detail/CarPriceInPlace'

// KAN-1265 PR 3 (the board's «Fahrzeug · preis-setzen»): the sale price is set
// in place, in a card between the car page's top and its open points, opened
// by the hero's «Preis ändern» and the open point's «Verkaufspreis setzen». An
// odd price, or a car a contract reserves, is asked about with a tick (KAN-920),
// never refused; an empty or non-positive amount is said and nothing is sent.

const ID = 'st-pip'
const BOUGHT: StockItemRead = {
  id: ID, stockNumber: 'S-000303', vehicleLabel: 'Škoda Kodiaq 2.0 TDI', vin: 'TMBJJ7NS5L8012345', vehicleId: null,
  condition: 'used', conditionChangeTargets: [], lifecycleStatus: 'in_stock', reservationState: 'none', bodyStyle: null, exteriorColour: null,
  odometerKm: 74800, firstRegistrationDate: '2021-03-15', basePrice: null, listPrice: null, effectivePrice: '52900.00',
  notionalInputTaxApplicable: null, notionalInputTaxRate: null, notionalInputTaxAmount: null,
  notionalInputTaxOverridden: false, purchasePrice: '29050.00', purchaseDate: '2026-11-02', purchaseInvoiceRef: null,
  supplierContactId: null, supplierLabel: null, supplierIsVatRegistered: null, orderDate: null, expectedDelivery: null,
  inStockAt: '2026-11-02T10:00:00Z', leftStockAt: null, notForListingAt: null, notForListingBy: null, notForListingByLabel: null, pipelineRef: null, locationId: null, locationLabel: null,
  valuationRefId: null, valuationRefSource: null, valuationRefAmount: null, valuationRefValuedAt: null,
  isInvoiceable: true, version: 3, createdAt: '2026-12-01T10:00:00Z', updatedAt: '2026-12-20T09:00:00Z',
}
/** Not bought, no sale price, a list price: an ordered new car in the pipeline. */
const ORDERED: StockItemRead = {
  ...BOUGHT, condition: 'new', lifecycleStatus: 'pipeline', vin: null, odometerKm: null, firstRegistrationDate: null,
  listPrice: '52900.00', effectivePrice: null, purchasePrice: null, purchaseDate: null, inStockAt: null,
}
const ALL_RIGHTS = ['stock_items', 'stock_acquisition', 'marketplace_publishing', 'sales_offers', 'sales_contracts']
const ITEM_PATH = new RegExp(`^/inventory/stock-items/${ID}$`)

interface Setup {
  item?: StockItemRead
  writable?: string[]
  /** The PATCH's answer; by default the item with the body applied and the next version. */
  patch?: FakeHandler
  /** PR 4: the margin preview's answer (`GET …/margin?price=`); none by default. */
  margin?: FakeHandler
  /** The session's modules (KAN-872); every one with prices by default. */
  readableModules?: Array<{ module: string; withPrices: boolean }>
}

const WITH_PRICES = (['stock', 'sales', 'valuations', 'contacts', 'vehicles'] as const).map((module) => ({ module, withPrices: true }))

const MARGIN_PATH = new RegExp(`^/inventory/stock-items/${ID}/margin$`)

function install({ item = BOUGHT, writable = ALL_RIGHTS, patch, margin, readableModules = WITH_PRICES }: Setup = {}) {
  const page = { items: [], nextCursor: null, total: 0, totalIsEstimate: false }
  let current = item
  const routes: FakeRoute[] = [
    {
      method: 'GET',
      match: /\/auth\/me$/,
      handler: () => ({
        user: { id: 'u-1', firstName: 'Mia', lastName: 'Muster', email: 'mia@example.ch', accessRoles: ['sales'], isDealerManager: false },
        activeDealership: { id: 'dealership-1', legalName: 'Test Motors AG' },
        memberships: [{ id: 'dealership-1', legalName: 'Test Motors AG' }],
        entitlements: ALL_ENTITLEMENTS,
        writableCapabilities: writable,
        readableModules,
      }),
    },
    { method: 'GET', match: /\/me\/preferences\//, handler: () => ({ payload: {} }) },
    { method: 'GET', match: /\/reference-data/, handler: () => ({ items: [], nextCursor: null }) },
    { method: 'GET', match: ITEM_PATH, handler: () => current },
    {
      method: 'PATCH',
      match: ITEM_PATH,
      handler:
        patch ??
        ((req) => (current = { ...current, ...(req.body as Partial<StockItemRead>), version: current.version + 1 })),
    },
    ...(margin ? [{ method: 'GET', match: MARGIN_PATH, handler: margin } satisfies FakeRoute] : []),
    { method: 'GET', match: new RegExp(`^/inventory/stock-items/${ID}/ledger-entries$`), handler: () => ({ items: [] }) },
    { method: 'GET', match: new RegExp(`^/inventory/stock-items/${ID}/media$`), handler: () => [] },
    { method: 'GET', match: new RegExp(`^/inventory/stock-items/${ID}/equipment$`), handler: () => ({ ausstattungCodes: [], extras: [], eigenschaften: [] }) },
    {
      method: 'GET',
      match: new RegExp(`^/inventory/stock-items/${ID}/publishing/autoscout24$`),
      handler: () =>
        ({
          id: 'pub-1', stockItemId: ID, channel: 'autoscout24', state: 'not_published', transmissionStatus: 'transmitted', lastPublishedAt: null,
          lastAttemptedAt: null, lastTransmissionError: null, blockingConditions: [], bemerkungen: null, haendlerbemerkungen: null,
          pdfDocumentRef: null, youtubeUrl: null, zusatztitel: null, zustandsbeschreibung: null, version: 1,
        }) as PublishingRead,
    },
    { method: 'GET', match: new RegExp(`^/inventory/stock-items/${ID}/website-listing$`), handler: () => status(404, { error: { code: 'not_found', message: 'x' } }) },
    { method: 'GET', match: /^\/sales\/offers$/, handler: () => page },
    { method: 'GET', match: /^\/sales\/contracts$/, handler: () => page },
  ]
  return installFakeBackend(routes)
}

function renderPage() {
  renderWithProviders(
    <Routes>
      <Route path="/stock/:id" element={<StockDetailPage />} />
    </Routes>,
    { route: `/stock/${ID}` },
  )
}

const T = (key: string, options?: Record<string, unknown>) => i18n.t(key, options)
const openPoints = () => screen.findByRole('region', { name: /offene[rn]? Punkte?$/ })
const card = () => screen.findByRole('region', { name: T('stockDetail.hero.price.caption') })
const queryCard = () => screen.queryByRole('region', { name: T('stockDetail.hero.price.caption') })
const field = (region: HTMLElement) => within(region).getByRole('textbox', { name: T('stockDetail.priceInPlace.field') })
const saveButton = (region: HTMLElement) => within(region).getByRole('button', { name: T('stockDetail.priceInPlace.save') })

async function openFromOpenPoint(user: ReturnType<typeof userEvent.setup>) {
  await user.click(within(await openPoints()).getByRole('button', { name: T('stockDetail.openPoints.noPrice.step') }))
  return card()
}

async function openFromHero(user: ReturnType<typeof userEvent.setup>) {
  await user.click(within(await screen.findByTestId('car-hero')).getByRole('button', { name: T('stockDetail.hero.price.change') }))
  return card()
}

async function typeAmount(user: ReturnType<typeof userEvent.setup>, region: HTMLElement, value: string) {
  await user.clear(field(region))
  if (value) await user.type(field(region), value)
}

afterEach(() => {
  cleanup()
  window.localStorage.clear()
})

describe('StockDetailPage — the price in place (KAN-1265 PR 3)', () => {
  it('«Verkaufspreis setzen» opens the card empty and focused, between the top and the open points, on the same tab', async () => {
    const user = userEvent.setup()
    install({ item: ORDERED })
    renderPage()

    const region = await openFromOpenPoint(user)
    expect(within(region).getByRole('heading', { level: 2 })).toHaveTextContent('Verkaufspreis setzen')
    expect(field(region)).toHaveValue('')
    expect(field(region)).toHaveFocus()
    expect(saveButton(region)).toHaveAttribute('data-variant', 'filled')
    // Below the hero, above the open points, which stay.
    const hero = screen.getByTestId('car-hero')
    expect(hero.compareDocumentPosition(region) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    expect(region.compareDocumentPosition(await openPoints()) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    expect(screen.getByRole('tab', { name: T('stockDetail.tabs.details') })).toHaveAttribute('aria-selected', 'true')
  })

  it('while the card is open its save is the one filled button below the header: every open-point step goes outline', async () => {
    const user = userEvent.setup()
    install({ item: ORDERED })
    renderPage()

    const box = await openPoints()
    const purchase = within(box).getByRole('button', { name: 'Einkauf erfassen' })
    expect(purchase).toHaveAttribute('data-variant', 'filled')
    const region = await openFromOpenPoint(user)
    expect(saveButton(region)).toHaveAttribute('data-variant', 'filled')
    expect(within(box).getAllByRole('button').filter((b) => b.getAttribute('data-variant') === 'filled')).toHaveLength(0)
    await user.click(within(region).getByRole('button', { name: T('common.cancel') }))
    expect(purchase).toHaveAttribute('data-variant', 'filled')
  })

  it('«Preis ändern» opens it as a change, on the price as it stands, focused', async () => {
    const user = userEvent.setup()
    install()
    renderPage()

    const region = await openFromHero(user)
    expect(within(region).getByRole('heading', { level: 2 })).toHaveTextContent('Verkaufspreis ändern')
    expect(field(region)).toHaveValue("CHF 52'900")
    expect(field(region)).toHaveFocus()
  })

  it('«Abbrechen» closes the card and sends nothing', async () => {
    const user = userEvent.setup()
    const backend = install()
    renderPage()

    const region = await openFromHero(user)
    await typeAmount(user, region, '49900')
    await user.click(within(region).getByRole('button', { name: T('common.cancel') }))
    expect(queryCard()).not.toBeInTheDocument()
    expect(backend.callsTo(ITEM_PATH, 'PATCH')).toHaveLength(0)
    expect(screen.getByTestId('car-hero-price-amount')).toHaveTextContent("CHF 52'900.00")
  })

  // KAN-1265 PR 14b (Anto, 27.12.2026, ruling ccc): the card is the one way to remove the price, asked once.
  it('«Verkaufspreis entfernen» asks once, then sends the price empty; «Behalten» sends nothing', async () => {
    const user = userEvent.setup()
    const backend = install()
    renderPage()

    const region = await openFromHero(user)
    await user.click(within(region).getByRole('button', { name: T('stockDetail.priceInPlace.remove.action') }))
    const question = within(region).getByTestId('car-price-remove-question')
    expect(question).toHaveTextContent(T('stockDetail.priceInPlace.remove.question'))
    await user.click(within(question).getByRole('button', { name: T('stockDetail.priceInPlace.remove.keep') }))
    expect(within(region).queryByTestId('car-price-remove-question')).toBeNull()
    expect(backend.callsTo(ITEM_PATH, 'PATCH')).toHaveLength(0)

    await user.click(within(region).getByRole('button', { name: T('stockDetail.priceInPlace.remove.action') }))
    await user.click(within(within(region).getByTestId('car-price-remove-question')).getByRole('button', { name: T('stockDetail.priceInPlace.remove.confirm') }))
    await waitFor(() => expect(queryCard()).not.toBeInTheDocument())
    expect(backend.callsTo(ITEM_PATH, 'PATCH').map((c) => c.body)).toEqual([{ effectivePrice: null }])
    const rows = [...(await openPoints()).querySelectorAll('[data-open-point]')].map((r) => r.getAttribute('data-open-point'))
    expect(rows).toContain('noPrice')
  })

  it('a car with no price offers no removal', async () => {
    const user = userEvent.setup()
    install({ item: ORDERED })
    renderPage()

    const region = await openFromOpenPoint(user)
    expect(within(region).queryByRole('button', { name: T('stockDetail.priceInPlace.remove.action') })).toBeNull()
  })

  it('an empty or zero amount says so after the press and sends nothing', async () => {
    const user = userEvent.setup()
    const backend = install({ item: ORDERED })
    renderPage()

    const region = await openFromOpenPoint(user)
    expect(within(region).queryByRole('alert')).not.toBeInTheDocument()
    await user.click(saveButton(region))
    expect(within(region).getByRole('alert')).toHaveTextContent('Bitte einen Betrag über null eingeben.')

    await typeAmount(user, region, '0')
    expect(within(region).queryByRole('alert')).not.toBeInTheDocument()
    await user.click(saveButton(region))
    expect(within(region).getByRole('alert')).toHaveTextContent('Bitte einen Betrag über null eingeben.')
    expect(backend.callsTo(ITEM_PATH, 'PATCH')).toHaveLength(0)
  })

  it('an odd price is asked about: without the tick nothing is sent, with it one PATCH under If-Match', async () => {
    const user = userEvent.setup()
    const backend = install({ item: ORDERED })
    renderPage()

    const region = await openFromOpenPoint(user)
    await typeAmount(user, region, '529000')
    expect(within(region).getByRole('status')).toHaveTextContent(
      "Der Preis ist mehr als dreimal so hoch wie der Listenpreis (CHF 52'900.00). Ein Tippfehler?",
    )
    const tick = within(region).getByRole('checkbox', { name: 'Ja, der Preis stimmt' })
    await user.click(saveButton(region))
    expect(region).toHaveTextContent(T('stockDetail.priceCheck.notConfirmed'))
    expect(backend.callsTo(ITEM_PATH, 'PATCH')).toHaveLength(0)

    // A new amount is a new question: the tick goes.
    await user.click(tick)
    await typeAmount(user, region, '520000')
    expect(within(region).getByRole('checkbox', { name: 'Ja, der Preis stimmt' })).not.toBeChecked()
    await user.click(within(region).getByRole('checkbox', { name: 'Ja, der Preis stimmt' }))
    await user.click(saveButton(region))

    await waitFor(() => expect(backend.callsTo(ITEM_PATH, 'PATCH')).toHaveLength(1))
    const [call] = backend.callsTo(ITEM_PATH, 'PATCH')
    expect(call.body).toEqual({ effectivePrice: '520000.00' })
    expect(call.headers.get('If-Match')).toBe('3')
    await waitFor(() => expect(queryCard()).not.toBeInTheDocument())
  })

  it('says a price far below the purchase price, and one outside the fixed range when there is no reference', async () => {
    const user = userEvent.setup()
    install()
    renderPage()

    let region = await openFromHero(user)
    await typeAmount(user, region, '5000')
    expect(within(region).getByRole('status')).toHaveTextContent(
      "Der Preis ist weniger als ein Drittel von dem, was der Einkaufspreis (CHF 29'050.00) sagt. Ein Tippfehler?",
    )
    cleanup()

    install({ item: { ...BOUGHT, purchasePrice: null, purchaseDate: null } })
    renderPage()
    region = await openFromHero(user)
    await typeAmount(user, region, '100')
    expect(within(region).getByRole('status')).toHaveTextContent(
      "Der Preis liegt ausserhalb des üblichen Bereichs von CHF 500.00 bis CHF 1'000'000.00. Ein Tippfehler?",
    )
  })

  it('a plausible price saves at once: the card closes, the hero shows it and its open point is gone', async () => {
    const user = userEvent.setup()
    const backend = install({ item: ORDERED })
    renderPage()

    const region = await openFromOpenPoint(user)
    await typeAmount(user, region, '49900')
    expect(within(region).queryByRole('status')).not.toBeInTheDocument()
    await user.click(saveButton(region))

    await waitFor(() => expect(queryCard()).not.toBeInTheDocument())
    expect(backend.callsTo(ITEM_PATH, 'PATCH').map((c) => c.body)).toEqual([{ effectivePrice: '49900.00' }])
    expect(screen.getByTestId('car-hero-price-amount')).toHaveTextContent("CHF 49'900.00")
    const rows = [...(await openPoints()).querySelectorAll('[data-open-point]')].map((r) => r.getAttribute('data-open-point'))
    expect(rows).not.toContain('noPrice')
  })

  it('a car a contract reserves asks the tick before its price changes', async () => {
    const user = userEvent.setup()
    const backend = install({ item: { ...BOUGHT, reservationState: 'reserved', reservedByContractNumber: 'V-000123' } })
    renderPage()

    const region = await openFromHero(user)
    await typeAmount(user, region, '49900')
    expect(within(region).getByRole('status')).toHaveTextContent(T('stockDetail.priceCheck.reservedBy', { contract: 'V-000123' }))
    await user.click(saveButton(region))
    expect(backend.callsTo(ITEM_PATH, 'PATCH')).toHaveLength(0)
    await user.click(within(region).getByRole('checkbox', { name: 'Ja, der Preis stimmt' }))
    await user.click(saveButton(region))
    await waitFor(() => expect(backend.callsTo(ITEM_PATH, 'PATCH')).toHaveLength(1))
  })

  it('a car not bought says when the margin shows, with the list price to compare; a reader without the figures gets no margin line', async () => {
    const user = userEvent.setup()
    install({ item: ORDERED })
    renderPage()

    let region = await openFromOpenPoint(user)
    expect(within(region).getByTestId('car-price-in-place-beside')).toHaveTextContent(
      "Die Marge zeigt sich, sobald der Einkauf gebucht ist. Zum Vergleich: Listenpreis CHF 52'900.00.",
    )
    cleanup()

    // BOUGHT carries no cost basis, as a reader «ohne Preise» receives it (PR 4): no line, nothing asked.
    const backend = install()
    renderPage()
    region = await openFromHero(user)
    await typeAmount(user, region, '49900')
    await new Promise((resolve) => setTimeout(resolve, MARGIN_PREVIEW_DEBOUNCE_MS + 100))
    expect(within(region).queryByTestId('car-price-in-place-beside')).not.toBeInTheDocument()
    expect(region).not.toHaveTextContent('Marge')
    expect(backend.callsTo(MARGIN_PATH)).toHaveLength(0)
  })

  it('a refused save is said in the card, a stale one with «Neu laden»', async () => {
    const user = userEvent.setup()
    install({ patch: () => status(409, { error: { code: 'conflict', message: 'stale', details: { currentVersion: 4 } } }) })
    renderPage()

    const region = await openFromHero(user)
    await typeAmount(user, region, '49900')
    await user.click(saveButton(region))

    expect(await within(region).findByRole('alert')).toHaveTextContent(T('apiRefusal.staleVersion'))
    expect(within(region).getByRole('button', { name: T('common.inlineEdit.reload') })).toBeInTheDocument()
    expect(queryCard()).toBeInTheDocument()
    expect(screen.getByTestId('car-hero-price-amount')).toHaveTextContent("CHF 52'900.00")
  })

  it('a role that may not write the stock item has no opener', async () => {
    install({ item: ORDERED, writable: ['sales_offers'] })
    renderPage()

    const box = await openPoints()
    expect(within(box).queryByRole('button', { name: T('stockDetail.openPoints.noPrice.step') })).not.toBeInTheDocument()
    cleanup()

    install({ writable: ['sales_offers'] })
    renderPage()
    expect(within(await screen.findByTestId('car-hero')).queryByRole('button', { name: T('stockDetail.hero.price.change') })).not.toBeInTheDocument()
    expect(queryCard()).not.toBeInTheDocument()
  })

  it('present mode shows no card, and the half-typed amount is still there afterwards', async () => {
    const user = userEvent.setup()
    install()
    renderPage()

    const region = await openFromHero(user)
    await typeAmount(user, region, '49900')
    await user.click(screen.getByRole('button', { name: T('common.moreActions') }))
    await user.click(await screen.findByRole('menuitem', { name: T('stockDetail.present.action') }))

    const present = await screen.findByTestId('stock-present-mode')
    expect(queryCard()).not.toBeInTheDocument()
    expect(present).not.toHaveTextContent(T('stockDetail.priceInPlace.titleChange'))

    await user.click(screen.getByRole('button', { name: T('stockDetail.present.exit') }))
    // Shown with its fixed decimals now that the field has lost the focus.
    await waitFor(() => expect(field(screen.getByTestId('car-price-in-place'))).toHaveValue("CHF 49'900.00"))
  })

  it('the price as it stands is not sent again: the press says there is nothing to save', async () => {
    const user = userEvent.setup()
    // Reserved, so an unchanged price must not even ask the tick.
    const backend = install({ item: { ...BOUGHT, reservationState: 'reserved', reservedByContractNumber: 'V-000091' } as StockItemRead })
    renderPage()

    const region = await openFromHero(user)
    expect(within(region).queryByRole('checkbox')).not.toBeInTheDocument()
    await user.click(saveButton(region))
    expect(within(region).getByRole('status')).toHaveTextContent(T('common.noChanges'))
    expect(backend.callsTo(ITEM_PATH, 'PATCH')).toHaveLength(0)
    expect(await card()).toBeInTheDocument()
  })

  it('with neither list nor purchase price, the car\'s valuation is the reference', async () => {
    const user = userEvent.setup()
    const backend = install({ item: { ...ORDERED, listPrice: null, valuationRefAmount: '13800.00', valuationRefSource: 'Bewertung' } })
    renderPage()

    const region = await openFromOpenPoint(user)
    expect(within(region).getByTestId('car-price-in-place-beside')).toHaveTextContent("Zum Vergleich: Bewertung CHF 13'800.00.")
    await typeAmount(user, region, '3900')
    await user.click(saveButton(region))
    expect(within(region).getByTestId('car-price-in-place-ask')).toHaveTextContent(
      "Der Preis ist weniger als ein Drittel von dem, was die Bewertung (CHF 13'800.00) sagt. Ein Tippfehler?",
    )
    expect(backend.callsTo(ITEM_PATH, 'PATCH')).toHaveLength(0)
  })

  it('Escape cancels, and the focus goes back to «Preis ändern»', async () => {
    const user = userEvent.setup()
    const backend = install()
    renderPage()

    await openFromHero(user)
    await user.keyboard('{Escape}')
    expect(queryCard()).not.toBeInTheDocument()
    expect(backend.callsTo(ITEM_PATH, 'PATCH')).toHaveLength(0)
    const change = within(screen.getByTestId('car-hero')).getByRole('button', { name: T('stockDetail.hero.price.change') })
    await waitFor(() => expect(change).toHaveFocus())
  })

  it('after a first price is saved, the focus lands on the hero\'s «Preis ändern»', async () => {
    const user = userEvent.setup()
    install({ item: ORDERED })
    renderPage()

    const region = await openFromOpenPoint(user)
    await typeAmount(user, region, '49900')
    await user.click(saveButton(region))
    await waitFor(() => expect(queryCard()).not.toBeInTheDocument())
    const change = await within(screen.getByTestId('car-hero')).findByRole('button', { name: T('stockDetail.hero.price.change') })
    await waitFor(() => expect(change).toHaveFocus())
  })

  it('an opener pressed while the card is open keeps the draft and gives the field the focus', async () => {
    const user = userEvent.setup()
    install({ item: ORDERED })
    renderPage()

    const region = await openFromOpenPoint(user)
    await typeAmount(user, region, '49900')
    await user.click(within(await openPoints()).getByRole('button', { name: T('stockDetail.openPoints.noPrice.step') }))
    expect(field(await card())).toHaveValue("CHF 49'900")
    await waitFor(() => expect(field(region)).toHaveFocus())
  })
})

// KAN-1265 PR 4, KAN-1327 (Anto, 24.12.2026): on a bought car the card shows the margin at
// the typed price beside its buttons — the server's (`GET …/margin?price=`), asked once the amount
// rests — and the board's amber line for a price below the cost basis; saving still goes. The cost
// basis is the first reference an odd price is judged against.
describe('StockDetailPage — the margin in the price card (KAN-1265 PR 4)', () => {
  const FIGURES: StockItemRead = { ...BOUGHT, costBasis: '27500.00', margin: '25400.00', marginPercent: '48.0' }
  // The server's answers by typed price (the screen never computes them).
  const ANSWERS: Record<string, { costBasis: string; margin: string; marginPercent: string }> = {
    '52900.00': { costBasis: '27500.00', margin: '25400.00', marginPercent: '48.0' },
    '31900.00': { costBasis: '27500.00', margin: '4400.00', marginPercent: '13.8' },
    '25000.00': { costBasis: '27500.00', margin: '-2500.00', marginPercent: '-10.0' },
    '5000.00': { costBasis: '27500.00', margin: '-22500.00', marginPercent: '-450.0' },
  }
  const answer: FakeHandler = (req) => ANSWERS[req.params.get('price') ?? ''] ?? status(422, { error: { code: 'x', message: 'x' } })
  const beside = (region: HTMLElement) => within(region).getByTestId('car-price-in-place-beside')

  it('shows the margin at the price in the field, asked once the typing rests', async () => {
    const user = userEvent.setup()
    const backend = install({ item: FIGURES, margin: answer })
    renderPage()

    const region = await openFromHero(user)
    await waitFor(() => expect(beside(region)).toHaveTextContent("Marge CHF 25'400.00 (48.0 %)"))
    await typeAmount(user, region, '31900')
    await waitFor(() => expect(beside(region)).toHaveTextContent("Marge CHF 4'400.00 (13.8 %)"))
    // Asked for the amounts that rested, never for each keystroke («3», «31», …).
    expect(new Set(backend.callsTo(MARGIN_PATH).map((c) => c.params.get('price')))).toEqual(new Set(['52900.00', '31900.00']))
    expect(within(region).queryByTestId('car-price-in-place-loss')).not.toBeInTheDocument()
  })

  it('while the margin is on its way, or when it cannot be asked, says the cost basis and that it is coming', async () => {
    const user = userEvent.setup()
    install({ item: FIGURES, margin: () => new Promise(() => {}) })
    renderPage()

    let region = await openFromHero(user)
    expect(beside(region)).toHaveTextContent("Kostenbasis CHF 27'500.00, die Marge wird gleich gerechnet")
    await typeAmount(user, region, '31900')
    await new Promise((resolve) => setTimeout(resolve, MARGIN_PREVIEW_DEBOUNCE_MS + 100))
    expect(beside(region)).toHaveTextContent("Kostenbasis CHF 27'500.00, die Marge wird gleich gerechnet")
    cleanup()

    const backend = install({ item: FIGURES, margin: () => status(500, { error: { code: 'internal', message: 'x' } }) })
    renderPage()
    region = await openFromHero(user)
    await waitFor(() => expect(backend.callsTo(MARGIN_PATH).length).toBeGreaterThan(0))
    expect(beside(region)).toHaveTextContent("Kostenbasis CHF 27'500.00, die Marge wird gleich gerechnet")
  })

  it('never shows the margin of an earlier amount for the one in the field', async () => {
    const user = userEvent.setup()
    // The first price answers; the typed one's answer is still on its way.
    install({ item: FIGURES, margin: (req) => (req.params.get('price') === '52900.00' ? ANSWERS['52900.00'] : new Promise(() => {})) })
    renderPage()

    const region = await openFromHero(user)
    await waitFor(() => expect(beside(region)).toHaveTextContent("Marge CHF 25'400.00 (48.0 %)"))
    await typeAmount(user, region, '31900')
    expect(beside(region)).toHaveTextContent("Kostenbasis CHF 27'500.00, die Marge wird gleich gerechnet")
    await new Promise((resolve) => setTimeout(resolve, MARGIN_PREVIEW_DEBOUNCE_MS + 100))
    expect(beside(region)).not.toHaveTextContent("25'400.00")
  })

  it('a price below the cost basis says the loss in amber, asks no tick, and saves', async () => {
    const user = userEvent.setup()
    const backend = install({ item: FIGURES, margin: answer })
    renderPage()

    const region = await openFromHero(user)
    await typeAmount(user, region, '25000')
    expect(await within(region).findByTestId('car-price-in-place-loss')).toHaveTextContent(
      "Unter der Kostenbasis: dieser Verkauf bringt einen Verlust von CHF 2'500.00. Speichern geht trotzdem.",
    )
    expect(beside(region)).toHaveTextContent("Marge − CHF 2'500.00 (−10.0 %)")
    expect(within(region).queryByRole('checkbox')).not.toBeInTheDocument()
    await user.click(saveButton(region))
    await waitFor(() => expect(backend.callsTo(ITEM_PATH, 'PATCH').map((c) => c.body)).toEqual([{ effectivePrice: '25000.00' }]))
  })

  it('judges an odd price against the cost basis first, and then says that sentence alone', async () => {
    const user = userEvent.setup()
    install({ item: { ...FIGURES, listPrice: '54900.00' }, margin: answer })
    renderPage()

    const region = await openFromHero(user)
    await typeAmount(user, region, '5000')
    expect(within(region).getByTestId('car-price-in-place-ask')).toHaveTextContent(
      "Der Preis ist weniger als ein Drittel von dem, was die Kostenbasis (CHF 27'500.00) sagt. Ein Tippfehler?",
    )
    await waitFor(() => expect(beside(region)).toHaveTextContent("Marge − CHF 22'500.00 (−450.0 %)"))
    // One message at a time: the question about the odd price, not the loss as well.
    expect(within(region).queryByTestId('car-price-in-place-loss')).not.toBeInTheDocument()
  })

  it('a reader of Bestand and Verkauf «ohne Preise» gets no margin line, no loss line and nothing asked', async () => {
    const user = userEvent.setup()
    // Both: the margin is withheld only when every module it belongs to is «ohne Preise» (KAN-872 Q2).
    const readableModules = WITH_PRICES.map((read) => (['stock', 'sales'].includes(read.module) ? { ...read, withPrices: false } : read))
    // Not bought: no «Die Marge zeigt sich …», only what the price is compared with.
    let backend = install({ item: ORDERED, readableModules, margin: answer })
    renderPage()
    let region = await openFromOpenPoint(user)
    await waitFor(() => expect(backend.callsTo(/\/auth\/me$/)).toHaveLength(1))
    expect(beside(region)).toHaveTextContent(/^Zum Vergleich: Listenpreis CHF 52'900\.00\.$/)
    cleanup()

    // Bought: no line, no request, and a price below what the car cost says no loss — the session
    // decides, even were a figure on the read (the server withholds them as well).
    backend = install({ item: FIGURES, readableModules, margin: answer })
    renderPage()
    region = await openFromHero(user)
    await typeAmount(user, region, '25000')
    await new Promise((resolve) => setTimeout(resolve, MARGIN_PREVIEW_DEBOUNCE_MS + 100))
    expect(within(region).queryByTestId('car-price-in-place-beside')).not.toBeInTheDocument()
    expect(within(region).queryByTestId('car-price-in-place-loss')).not.toBeInTheDocument()
    expect(backend.callsTo(MARGIN_PATH)).toHaveLength(0)
  })

  // KAN-1265 PR 9a-2 (ruling f): the order card's «Kostenbasis und Marge gibt es, …» follows the same session rule.
  it("the order card says when cost basis and margin come only to a reader with prices", async () => {
    const costLater = i18n.t('stockDetail.order.costLater')
    install({ item: ORDERED })
    renderPage()
    expect(await screen.findByText(costLater)).toBeInTheDocument()
    cleanup()

    const backend = install({ item: ORDERED, readableModules: WITH_PRICES.map((read) => (['stock', 'sales'].includes(read.module) ? { ...read, withPrices: false } : read)) })
    renderPage()
    await screen.findByText(i18n.t('stockDetail.order.title'))
    await waitFor(() => expect(backend.callsTo(/\/auth\/me$/)).toHaveLength(1))
    expect(screen.queryByText(costLater)).not.toBeInTheDocument()
  })

  it("a VAT-charging supplier's car while the Betrieb has no VAT rate: no cost basis, no promise, nothing asked (KAN-1327)", async () => {
    const user = userEvent.setup()
    const unknown = { costBasis: null, margin: null, marginPercent: null }
    const backend = install({ item: { ...FIGURES, purchasePrice: '27500.00', supplierIsVatRegistered: true, ...unknown }, margin: () => unknown })
    renderPage()

    const region = await openFromHero(user)
    await new Promise((resolve) => setTimeout(resolve, MARGIN_PREVIEW_DEBOUNCE_MS + 100))
    expect(within(region).queryByTestId('car-price-in-place-beside')).not.toBeInTheDocument()
    expect(backend.callsTo(MARGIN_PATH)).toHaveLength(0)
  })
})
