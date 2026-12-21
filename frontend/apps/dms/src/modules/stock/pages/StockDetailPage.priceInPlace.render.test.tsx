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
  inStockAt: '2026-11-02T10:00:00Z', leftStockAt: null, pipelineRef: null, locationId: null, locationLabel: null,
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
}

function install({ item = BOUGHT, writable = ALL_RIGHTS, patch }: Setup = {}) {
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

  it('a car not bought says when the margin shows, with the list price to compare; a bought car shows no margin line yet', async () => {
    const user = userEvent.setup()
    install({ item: ORDERED })
    renderPage()

    let region = await openFromOpenPoint(user)
    expect(within(region).getByTestId('car-price-in-place-beside')).toHaveTextContent(
      "Die Marge zeigt sich, sobald der Einkauf gebucht ist. Zum Vergleich: Listenpreis CHF 52'900.00.",
    )
    cleanup()

    install()
    renderPage()
    region = await openFromHero(user)
    expect(within(region).queryByTestId('car-price-in-place-beside')).not.toBeInTheDocument()
    expect(region).not.toHaveTextContent('Marge')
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
