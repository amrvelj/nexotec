// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { Navigate, Route, Routes } from 'react-router-dom'
import { cleanup, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { ALL_ENTITLEMENTS, ALL_READABLE_MODULES, installFakeBackend, type FakeRoute } from '../../../test/fakeBackend'
import { CODED_REFERENCE_ROUTES, configurationRead } from '../../vehicle/test/configuratorFixtures'
import { detailsPresent } from '../../vehicle/test/catalogueDetails'
import type { CatalogueSpecificationRead, StockItemRead } from '../../../api/types'
import { StockDetailPage } from './StockDetailPage'

// KAN-927 PR-3 (PRD-Stock FR-I-23; UI/UX Specification «Present mode») —
// «Präsentieren»: the car full screen for the customer, from the stock row
// menu (the detail's overflow, the list's ⋯). It carries the car — photos,
// name, hero facts, the price with its discount, technical data, options —
// and no cost, margin, supplier, internal reference, Wagenbuch, valuation or
// note, for every role: a presentation boundary, not a permission one.

const ID = 'st-1'
// Every internal figure is set, each to a value that appears nowhere else, so
// its absence from the presentation is a real assertion.
const ITEM = {
  id: ID,
  stockNumber: 'S-000927',
  vehicleLabel: 'VW Golf GTI',
  vin: 'WVWZZZ1KZAW927001',
  vehicleId: 'veh-1',
  configurationId: 'cfg-1',
  condition: 'used',
  lifecycleStatus: 'in_stock',
  reservationState: 'none',
  leftStockAt: null,
  conditionChangeTargets: [],
  firstRegistrationDate: '2021-03-15',
  odometerKm: 42000,
  exteriorColour: 'Kings Red',
  listPrice: '32000.00',
  effectivePrice: '29500.00',
  purchasePrice: '21111.00',
  purchaseDate: '2026-02-01',
  purchaseInvoiceRef: 'RE-SECRET-77',
  supplierLabel: 'Garage Lieferant AG',
  supplierIsVatRegistered: true,
  notionalInputTaxAmount: '1333.33',
  notionalInputTaxApplicable: true,
  notionalInputTaxRate: '8.1',
  locationLabel: 'Halle Nord',
  valuationRefAmount: '19876.00',
  // KAN-1265 PR 4: the car page's cost basis and margin.
  costBasis: '20444.44',
  margin: '6666.66',
  marginPercent: '24.6',
  valuationRefSource: 'manual',
  inStockAt: '2026-03-02T10:00:00Z',
  version: 3,
  createdAt: '2026-03-01T00:00:00Z',
  updatedAt: '2026-03-01T00:00:00Z',
} as unknown as StockItemRead

const CONFIGURATION = configurationRead({ notes: 'Händlernotiz: Kunde drückt auf den Preis' })
const SPECIFICATION = {
  images: [
    { imageKey: 'ext-l', bildTyp: 'L', bildArt: 'A', imageUrl: 'https://img.example/golf-front.jpg', sequence: 1 },
    { imageKey: 'int-l', bildTyp: 'L', bildArt: 'I', imageUrl: 'https://img.example/golf-inside.jpg', sequence: 2 },
    { imageKey: 'ext-s', bildTyp: 'S', bildArt: 'A', imageUrl: 'https://img.example/golf-thumb.jpg', sequence: 3 },
  ],
  imagesAvailable: true,
  details: detailsPresent,
} as unknown as CatalogueSpecificationRead

const LEDGER = { items: [{ id: 'le-1', category: 'reconditioning', amount: '777.00', occurredAt: '2026-03-03', sourceRef: 'Werkstatt-Beleg 55' }] }

function session(writableCapabilities: string[]): FakeRoute {
  return {
    method: 'GET',
    match: /\/auth\/me$/,
    handler: () => ({
      user: { id: 'u-1', firstName: 'Mia', lastName: 'Muster', email: 'mia@example.ch', accessRoles: ['sales'], isDealerManager: false },
      activeDealership: { id: 'dealership-1', legalName: 'Test Motors AG' },
      memberships: [{ id: 'dealership-1', legalName: 'Test Motors AG' }],
      entitlements: ALL_ENTITLEMENTS,
      writableCapabilities,
      readableModules: ALL_READABLE_MODULES,
    }),
  }
}

const WRITES = ['stock_items', 'stock_acquisition', 'configurations', 'sales_offers', 'sales_contracts']

function install(writable: string[] = WRITES, item: StockItemRead = ITEM) {
  const page = { items: [], nextCursor: null, total: 0, totalIsEstimate: false }
  return installFakeBackend([
    session(writable),
    ...CODED_REFERENCE_ROUTES,
    { method: 'GET', match: /\/reference-data\/[a-z_]+$/, handler: () => ({ items: [], nextCursor: null }) },
    { method: 'GET', match: new RegExp(`^/inventory/stock-items/${ID}$`), handler: () => item },
    { method: 'GET', match: new RegExp(`^/inventory/stock-items/${ID}/ledger-entries$`), handler: () => LEDGER },
    // KAN-1265 PR 2: the photos and the listing the open points read.
    { method: 'GET', match: new RegExp(`^/inventory/stock-items/${ID}/media$`), handler: () => [] },
    { method: 'GET', match: new RegExp(`^/inventory/stock-items/${ID}/publishing/autoscout24$`), handler: () => ({ state: 'not_published', blockingConditions: [] }) },
    { method: 'GET', match: /^\/configurations\/cfg-1$/, handler: () => CONFIGURATION },
    { method: 'GET', match: /^\/catalogue\/variants\/v1\/specification$/, handler: () => SPECIFICATION },
    { method: 'GET', match: /^\/sales\/offers$/, handler: () => page },
    { method: 'GET', match: /^\/sales\/contracts$/, handler: () => page },
  ])
}

function renderPage(state?: unknown) {
  renderWithProviders(
    <Routes>
      <Route path="/start" element={<Navigate to={`/stock/${ID}`} state={state} />} />
      <Route path="/stock/:id" element={<StockDetailPage />} />
    </Routes>,
    { route: state ? '/start' : `/stock/${ID}` },
  )
}

async function openPresentation(user: ReturnType<typeof userEvent.setup>) {
  await screen.findAllByText('VW Golf GTI')
  await user.click(screen.getByRole('button', { name: i18n.t('common.moreActions') }))
  await user.click(await screen.findByRole('menuitem', { name: i18n.t('stockDetail.present.action') }))
  return screen.findByTestId('stock-present-mode')
}

afterEach(() => cleanup())

describe('StockDetailPage — «Präsentieren» (KAN-927, FR-I-23)', () => {
  it('shows the car, its price with the discount, photos and technical data', async () => {
    const user = userEvent.setup()
    install()
    renderPage()

    const present = await openPresentation(user)

    expect(within(present).getByText('VW Golf GTI')).toBeInTheDocument()
    expect(within(present).getByTestId('present-price')).toHaveTextContent("CHF 29'500.00")
    expect(within(present).getByTestId('present-price')).toHaveTextContent("CHF 32'000.00")
    expect(within(present).getByTestId('present-discount')).toHaveTextContent(
      i18n.t('stockDetail.present.discount', { amount: "CHF 2'500.00" }),
    )
    expect(within(present).getByText('42\'000 km')).toBeInTheDocument()
    expect(within(present).getByText('Kings Red')).toBeInTheDocument()
    expect(await within(present).findByTestId('configuration-technical-data')).toBeInTheDocument()
    // The large catalogue photos, never the thumbnail.
    const photos = await within(present).findByTestId('present-photos')
    const sources = [...photos.querySelectorAll('img')].map((img) => img.getAttribute('src'))
    expect(sources).toEqual(['https://img.example/golf-front.jpg', 'https://img.example/golf-inside.jpg'])
  })

  it('carries no cost, margin, supplier, internal reference, Wagenbuch, valuation or note — the render asserts their absence', async () => {
    const user = userEvent.setup()
    install()
    renderPage()

    const present = await openPresentation(user)
    await within(present).findByTestId('configuration-technical-data')
    const text = present.textContent ?? ''

    for (const internal of [
      'S-000927', // stock number
      'WVWZZZ1KZAW927001', // VIN, an internal identity on this screen
      "21'111.00", // purchase price
      'RE-SECRET-77', // purchase invoice
      'Garage Lieferant AG', // supplier
      "1'333.33", // notional input tax
      'Halle Nord', // location
      "19'876.00", // valuation
      "20'444.44", // cost basis (KAN-1265 PR 4)
      "6'666.66", // margin
      '24.6 %',
      "777.00", // Wagenbuch
      'Werkstatt-Beleg 55',
      'Händlernotiz', // the configuration's note
    ]) {
      expect(text).not.toContain(internal)
    }
    // KAN-1265: the car page's top — its purchase badge, price box and last change — stays behind it.
    expect(within(present).queryByTestId('car-hero')).not.toBeInTheDocument()
    // PR 4: the cost basis and margin are the page's behind it, never the presentation's.
    expect(screen.getByTestId('car-hero-cost-basis')).toHaveTextContent("CHF 20'444.44")
    expect(within(present).queryByTestId('stock-last-changed')).not.toBeInTheDocument()
    // KAN-1265 PR 2: so do the open points and the «Keine offenen Punkte» line (the page behind has them).
    await waitFor(() => expect(document.querySelector('[data-open-points-box], [data-open-points-done]')).not.toBeNull())
    expect(present.querySelector('[data-open-points-box], [data-open-points-done]')).toBeNull()
    for (const label of [
      i18n.t('stockDetail.hero.state.bought'),
      i18n.t('stockDetail.hero.price.change'),
      i18n.t('stockDetail.hero.price.inclVat'),
      i18n.t('stockDetail.hero.price.costBasis'),
      i18n.t('stockDetail.hero.price.internal'),
      i18n.t('stockDetail.hero.lastChanged', { date: '01.03.2026' }),
      i18n.t('stockDetail.purchase.title'),
      i18n.t('stockDetail.commercial.title'),
      i18n.t('stockDetail.tabs.wagenbuch'),
      i18n.t('stockDetail.configuration.edit'),
      i18n.t('stockDetail.openPoints.notPublished.title'),
      i18n.t('stockDetail.openPoints.none'),
    ]) {
      expect(text).not.toContain(label)
    }
    // No tab of the detail — Bewertung, Wagenbuch, deals — inside the presentation.
    expect(within(present).queryAllByRole('tab')).toEqual([])
    expect(within(present).queryByTestId('configuration-internal-badges')).not.toBeInTheDocument()
    // No row menu and no header actions inside the presentation.
    expect(within(present).queryByRole('button', { name: i18n.t('common.moreActions') })).not.toBeInTheDocument()
  })

  // KAN-1265 PR 12c (Anto, 26.12.2026, ruling nn): the take-over facts and the amber km note are internal.
  it('shows neither the take-over facts nor the amber note at the km', async () => {
    const user = userEvent.setup()
    install(WRITES, {
      ...ITEM,
      purchasePrice: '21500.00',
      purchaseDate: '2026-03-01',
      keyCount: 1,
      tyres: 'summer_and_winter',
      takeOverCondition: 'Steinschlag Frontscheibe',
      odometerBelowEarlier: { earlierKm: 52000, source: 'valuation' },
    } as StockItemRead)
    renderPage()

    expect(await screen.findByTestId('stock-detail-km-below-earlier')).toBeInTheDocument()
    const present = await openPresentation(user)
    await within(present).findByTestId('configuration-technical-data')

    expect(within(present).queryByTestId('stock-detail-km-below-earlier')).not.toBeInTheDocument()
    expect(present).not.toHaveTextContent("52'000 km")
    expect(present).not.toHaveTextContent(i18n.t('stockDetail.purchase.technical.keyCount'))
    expect(present).not.toHaveTextContent(i18n.t('stockDetail.purchase.technical.tyres'))
    expect(present).not.toHaveTextContent(i18n.t('stockDetail.tyres.summer_and_winter'))
    expect(present).not.toHaveTextContent('Steinschlag Frontscheibe')
  })

  it('«Nicht inserieren» — its line, its «Rückgängig» and the header badge — stays on the page behind (KAN-1265 PR 6)', async () => {
    const user = userEvent.setup()
    install([...WRITES, 'marketplace_publishing'], {
      ...ITEM,
      notForListingAt: '2026-03-01T10:00:00Z',
      notForListingBy: 'u-1',
      notForListingByLabel: 'Peter Keller',
    } as StockItemRead)
    renderPage()

    expect(await screen.findByText('Wird nicht inseriert (Peter Keller, 01.03.2026).')).toBeInTheDocument()
    const present = await openPresentation(user)
    await within(present).findByTestId('configuration-technical-data')

    expect(present).not.toHaveTextContent(i18n.t('stockDetail.hero.notForListing'))
    expect(present.querySelector('[data-not-for-listing]')).toBeNull()
    expect(within(present).queryByRole('button', { name: i18n.t('stockDetail.openPoints.notForListing.undo') })).not.toBeInTheDocument()
    expect(within(present).queryByRole('button', { name: i18n.t('stockDetail.openPoints.notForListing.mark') })).not.toBeInTheDocument()
    expect(document.querySelector('[data-not-for-listing]')).not.toBeNull()
  })

  it('is offered to a role that may write nothing — a presentation boundary, not a permission', async () => {
    const user = userEvent.setup()
    install([])
    renderPage()

    expect(await openPresentation(user)).toBeInTheDocument()
  })

  it('«Präsentation beenden» and Escape return to the full detail, nothing to unlock', async () => {
    const user = userEvent.setup()
    install()
    renderPage()

    await openPresentation(user)
    await user.click(screen.getByRole('button', { name: i18n.t('stockDetail.present.exit') }))
    await waitFor(() => expect(screen.queryByTestId('stock-present-mode')).not.toBeInTheDocument())
    expect(screen.getByRole('tab', { name: new RegExp(i18n.t('stockDetail.tabs.wagenbuch')) })).toBeInTheDocument()

    await openPresentation(user)
    await user.keyboard('{Escape}')
    await waitFor(() => expect(screen.queryByTestId('stock-present-mode')).not.toBeInTheDocument())
  })

  it('the Stock list\'s «Präsentieren» opens the car straight into the presentation', async () => {
    install()
    renderPage({ stockOpenAction: 'present' })

    expect(await screen.findByTestId('stock-present-mode')).toBeInTheDocument()
  })

  it('without a discount it shows the one price; without any price, «Preis auf Anfrage»', async () => {
    const user = userEvent.setup()
    install(WRITES, { ...ITEM, effectivePrice: null })
    renderPage()
    const present = await openPresentation(user)
    expect(within(present).getByTestId('present-price')).toHaveTextContent(/^CHF 32'000\.00$/)
    expect(within(present).queryByTestId('present-discount')).not.toBeInTheDocument()
    cleanup()

    install(WRITES, { ...ITEM, effectivePrice: null, listPrice: null })
    renderPage()
    const unpriced = await openPresentation(user)
    expect(within(unpriced).getByTestId('present-price')).toHaveTextContent(i18n.t('stockDetail.present.priceOnRequest'))
  })
})
