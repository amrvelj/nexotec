// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { cleanup, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { ALL_ENTITLEMENTS, installFakeBackend, type FakeRoute } from '../../../test/fakeBackend'
import type { StockItemRead } from '../../../api/types'
import { StockDetailPage } from './StockDetailPage'

// KAN-1265 (Anto's ruling of 21.12.2026): the car page's top sits above
// today's tabs; «Preis ändern» opens the price in place (PR 3); the page says
// when the car was last changed. The header keeps its actions (ADR-061, KAN-571).

const ID = 'st-1265'
const ITEM: StockItemRead = {
  id: ID, stockNumber: 'S-001265', vehicleLabel: 'Škoda Kodiaq 2.0 TDI', vin: 'TMBJJ7NS5L8012345', vehicleId: null,
  condition: 'used', conditionChangeTargets: [], lifecycleStatus: 'in_stock', reservationState: 'none', bodyStyle: null, exteriorColour: null,
  odometerKm: 74800, firstRegistrationDate: '2021-03-15', basePrice: null, listPrice: null, effectivePrice: '52900.00',
  notionalInputTaxApplicable: null, notionalInputTaxRate: null, notionalInputTaxAmount: null,
  notionalInputTaxOverridden: false, purchasePrice: '29050.00', purchaseDate: '2026-11-02', purchaseInvoiceRef: null,
  supplierContactId: null, supplierLabel: null, supplierIsVatRegistered: null, orderDate: null, expectedDelivery: null,
  inStockAt: '2026-11-02T10:00:00Z', leftStockAt: null, notForListingAt: null, notForListingBy: null, notForListingByLabel: null, pipelineRef: null, locationId: null, locationLabel: null,
  valuationRefId: null, valuationRefSource: null, valuationRefAmount: null, valuationRefValuedAt: null,
  isInvoiceable: true, version: 3, createdAt: '2026-11-01T00:00:00Z', updatedAt: '2026-12-20T09:00:00Z',
}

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
    }),
  }
}

function install(writable: string[]) {
  const page = { items: [], nextCursor: null, total: 0, totalIsEstimate: false }
  installFakeBackend([
    session(writable),
    { method: 'GET', match: /\/reference-data/, handler: () => ({ items: [], nextCursor: null }) },
    { method: 'GET', match: new RegExp(`^/inventory/stock-items/${ID}$`), handler: () => ITEM },
    { method: 'GET', match: new RegExp(`^/inventory/stock-items/${ID}/ledger-entries$`), handler: () => ({ items: [] }) },
    { method: 'GET', match: new RegExp(`^/inventory/stock-items/${ID}/media$`), handler: () => [] },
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
}

function renderPage(route = `/stock/${ID}`) {
  renderWithProviders(
    <Routes>
      <Route path="/stock/:id" element={<StockDetailPage />} />
    </Routes>,
    { route },
  )
}

afterEach(() => cleanup())

describe('StockDetailPage — the car page\'s top (KAN-1265)', () => {
  it('shows the hero above today\'s tabs, says when the car was last changed, and keeps the header\'s actions', async () => {
    install(['stock_items', 'sales_offers', 'sales_contracts'])
    renderPage()

    const hero = await screen.findByTestId('car-hero')
    expect(within(hero).getByTestId('car-hero-price-amount')).toHaveTextContent("CHF 52'900.00")
    expect(screen.getByTestId('stock-last-changed')).toHaveTextContent('Zuletzt geändert: 20.12.2026')
    // One identity header: the name and the badges in the kit's header, the hero holds neither
    // (the Details tab's «Identität» card keeps its own editable name below, as today).
    const header = document.querySelector('[data-record-header]') as HTMLElement
    expect(within(header).getByText('Škoda Kodiaq 2.0 TDI')).toBeInTheDocument()
    expect(hero).not.toHaveTextContent('Škoda Kodiaq 2.0 TDI')
    expect(hero).not.toHaveTextContent('S-001265')
    expect(within(header).getByTestId('car-badges')).toHaveTextContent('OccasionEingekauft')
    expect(within(hero).queryByTestId('car-badges')).not.toBeInTheDocument()
    // The hero comes before the tabs.
    const tabs = screen.getByRole('tablist')
    expect(hero.compareDocumentPosition(tabs) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    expect(screen.getByRole('button', { name: i18n.t('stockDetail.actions.createContract') })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: i18n.t('stockDetail.actions.createOffer') })).toBeInTheDocument()
  })

  it('«Preis ändern» opens the price in place, on the tab the user is on (KAN-1265 PR 3)', async () => {
    const user = userEvent.setup()
    install(['stock_items'])
    renderPage(`/stock/${ID}?tab=publishing`)

    const hero = await screen.findByTestId('car-hero')
    await user.click(within(hero).getByRole('button', { name: i18n.t('stockDetail.hero.price.change') }))

    const card = await screen.findByRole('region', { name: i18n.t('stockDetail.hero.price.caption') })
    const editor = within(card).getByRole('textbox', { name: i18n.t('stockDetail.priceInPlace.field') })
    // KAN-168: grouped, with CHF, on the saved price, and it takes the focus.
    expect(editor).toHaveValue("CHF 52'900")
    expect(editor).toHaveFocus()
    expect(screen.getByRole('tab', { name: i18n.t('stockDetail.tabs.publishing') })).toHaveAttribute('aria-selected', 'true')
  })

  it('a role that may not write the stock item gets no «Preis ändern»', async () => {
    install([])
    renderPage()

    const hero = await screen.findByTestId('car-hero')
    expect(within(hero).getByTestId('car-hero-price')).toHaveTextContent('inkl. MWST')
    expect(within(hero).queryByRole('button', { name: i18n.t('stockDetail.hero.price.change') })).not.toBeInTheDocument()
  })
})
