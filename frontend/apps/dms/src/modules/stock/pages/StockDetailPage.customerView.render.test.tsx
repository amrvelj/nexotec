// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { Route, Routes, useLocation } from 'react-router-dom'
import { cleanup, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { BreadcrumbProvider, type BreadcrumbSegment } from '@nexotec/ui-kit'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { ALL_ENTITLEMENTS, ALL_READABLE_MODULES, installFakeBackend } from '../../../test/fakeBackend'
import { CODED_REFERENCE_ROUTES, configurationRead } from '../../vehicle/test/configuratorFixtures'
import { detailsPresent } from '../../vehicle/test/catalogueDetails'
import type { CatalogueSpecificationRead, StockItemRead } from '../../../api/types'
import { StockDetailPage } from './StockDetailPage'

// KAN-1265 PR 14b (Anto, 27.12.2026, rulings zz, aaa, bbb): «Kundenansicht» on the car page is the Stock list's
// switch for the session, in the page: while it is on, the page shows only the customer's three tabs under the
// customer's hero — no header action, open point, cost or margin, no «Verlauf» — until «Kundenansicht beenden».
// The customer's «Fahrzeugdaten» are the car's facts and the price.

const ID = 'st-1'
// Each internal value is one that appears nowhere else, so its absence is a real assertion.
const ITEM = {
  id: ID, stockNumber: 'S-000927', vehicleLabel: 'VW Golf GTI', vin: 'WVWZZZ1KZAW927001', vehicleId: 'veh-1', configurationId: 'cfg-1',
  condition: 'used', lifecycleStatus: 'in_stock', reservationState: 'none', leftStockAt: null, conditionChangeTargets: [],
  firstRegistrationDate: '2021-03-15', odometerKm: 42000, exteriorColour: 'Kings Red', listPrice: '32000.00', effectivePrice: '29500.00',
  purchasePrice: '21111.00', purchaseDate: '2026-02-01', purchaseInvoiceRef: 'RE-SECRET-77', supplierLabel: 'Garage Lieferant AG',
  supplierIsVatRegistered: true, notionalInputTaxAmount: '1333.33', notionalInputTaxApplicable: true, notionalInputTaxRate: '8.1',
  locationLabel: 'Halle Nord', valuationRefAmount: '19876.00', valuationRefSource: 'manual', costBasis: '20444.44', margin: '6666.66',
  marginPercent: '24.6', landedCostTotal: '555.55', plate: 'ZH 927001', lastMfkDate: '2025-06-01', previousOwnerCount: 2,
  serviceBookComplete: true, internalNote: 'Händler-Merkzettel', inStockAt: '2026-03-02T10:00:00Z', version: 3,
  createdAt: '2026-03-01T00:00:00Z', updatedAt: '2026-03-01T00:00:00Z',
} as unknown as StockItemRead

const SPECIFICATION = { images: [], imagesAvailable: false, details: detailsPresent } as unknown as CatalogueSpecificationRead
const PAGE = { items: [], nextCursor: null, total: 0, totalIsEstimate: false }

function install() {
  return installFakeBackend([
    {
      method: 'GET',
      match: /\/auth\/me$/,
      handler: () => ({
        user: { id: 'u-1', firstName: 'Mia', lastName: 'Muster', email: 'mia@example.ch', accessRoles: ['sales'], isDealerManager: false },
        activeDealership: { id: 'dealership-1', legalName: 'Test Motors AG' },
        memberships: [{ id: 'dealership-1', legalName: 'Test Motors AG' }],
        entitlements: ALL_ENTITLEMENTS,
        writableCapabilities: ['stock_items', 'stock_acquisition', 'configurations', 'sales_offers', 'sales_contracts', 'marketplace_publishing'],
        readableModules: ALL_READABLE_MODULES,
      }),
    },
    ...CODED_REFERENCE_ROUTES,
    { method: 'GET', match: /\/reference-data\/[a-z_]+$/, handler: () => ({ items: [], nextCursor: null }) },
    { method: 'GET', match: new RegExp(`^/inventory/stock-items/${ID}$`), handler: () => ITEM },
    { method: 'GET', match: new RegExp(`^/inventory/stock-items/${ID}/ledger-entries$`), handler: () => ({ items: [] }) },
    { method: 'GET', match: new RegExp(`^/inventory/stock-items/${ID}/media$`), handler: () => [{ id: 'm-1', position: 1, url: 'https://img.example/own.jpg' }] },
    { method: 'GET', match: new RegExp(`^/inventory/stock-items/${ID}/history$`), handler: () => ({ entries: [] }) },
    { method: 'GET', match: new RegExp(`^/inventory/stock-items/${ID}/publishing/autoscout24$`), handler: () => ({ state: 'not_published', blockingConditions: [] }) },
    { method: 'GET', match: /^\/configurations\/cfg-1$/, handler: () => configurationRead({ notes: 'Händlernotiz: Kunde drückt auf den Preis' }) },
    { method: 'GET', match: /^\/catalogue\/variants\/v1\/specification$/, handler: () => SPECIFICATION },
    { method: 'GET', match: /^\/sales\/offers$/, handler: () => PAGE },
    { method: 'GET', match: /^\/sales\/contracts$/, handler: () => PAGE },
  ])
}

function Where() {
  const location = useLocation()
  return <output data-testid="where">{location.search}</output>
}

function renderPage(search = '') {
  renderWithProviders(
    <>
      <Routes>
        <Route path="/stock/:id" element={<StockDetailPage />} />
      </Routes>
      <Where />
    </>,
    { route: `/stock/${ID}${search}` },
  )
}

const startButton = () => screen.findByRole('button', { name: i18n.t('stockList.customerView.start') })
const tabNames = () => screen.getAllByRole('tab').map((tab) => tab.textContent)

afterEach(() => {
  cleanup()
  window.sessionStorage.clear()
})

describe('StockDetailPage — «Kundenansicht» in the page (KAN-1265 PR 14b)', () => {
  it('shows only the customer\'s three tabs and the customer\'s facts, and ends with one click', async () => {
    const user = userEvent.setup()
    install()
    renderPage()
    await user.click(await startButton())

    const view = await screen.findByTestId('car-presentation')
    expect(screen.getByRole('button', { name: i18n.t('stockList.customerView.end') })).toHaveAttribute('aria-pressed', 'true')
    expect(tabNames()).toEqual([i18n.t('stockDetail.tabs.details'), `${i18n.t('stockDetail.tabs.publishing')}1`, i18n.t('stockDetail.tabs.technical')])
    // Ruling aaa: the car's facts and the price, the list price struck through.
    const rows = [...within(view).getByTestId('car-vehicle-data').querySelectorAll('[data-testid^="vehicle-data-"]')].map((row) =>
      row.getAttribute('data-testid'),
    )
    expect(rows).toEqual(
      ['firstRegistration', 'odometer', 'exteriorColour', 'body', 'engine', 'gearboxDrive', 'lastMfk', 'previousOwners', 'serviceBook', 'price'].map(
        (id) => `vehicle-data-${id}`,
      ),
    )
    expect(within(view).getByTestId('presentation-price')).toHaveTextContent("CHF 29'500.00CHF 32'000.00")

    await user.click(screen.getByRole('button', { name: i18n.t('stockList.customerView.end') }))
    await waitFor(() => expect(screen.queryByTestId('car-presentation')).toBeNull())
    expect(tabNames()).toContain(i18n.t('stockDetail.tabs.wagenbuch'))
    expect(await screen.findByTestId('car-purchase-card')).toBeInTheDocument()
  })

  it('carries nothing internal on any of its tabs — no header action, open point, cost, margin or «Verlauf»', async () => {
    const user = userEvent.setup()
    install()
    renderPage()
    await user.click(await startButton())
    await screen.findByTestId('presentation-overview')
    let text = document.body.textContent ?? ''
    await user.click(screen.getByRole('tab', { name: new RegExp(`^${i18n.t('stockDetail.tabs.publishing')}`) }))
    await screen.findByTestId('present-photos')
    text += document.body.textContent ?? ''
    await user.click(screen.getByRole('tab', { name: i18n.t('stockDetail.tabs.technical') }))
    await screen.findByTestId('configuration-technical-data')
    text += document.body.textContent ?? ''

    for (const internal of [
      'S-000927', 'WVWZZZ1KZAW927001', 'ZH 927001', "21'111.00", 'RE-SECRET-77', 'Garage Lieferant AG', "1'333.33", 'Halle Nord',
      "19'876.00", "20'444.44", "6'666.66", '24.6 %', "555.55", 'Händlernotiz', 'Händler-Merkzettel',
      i18n.t('stockDetail.history.title'), // ruling bbb
      i18n.t('stockDetail.overview.purchase.titleBought'),
      i18n.t('stockDetail.hero.price.change'),
      i18n.t('stockDetail.hero.price.costBasis'),
      i18n.t('stockDetail.hero.lastChanged', { date: '01.03.2026' }),
      i18n.t('stockDetail.spec.stockNumber'),
      i18n.t('stockDetail.overview.vehicleData.location'),
    ]) {
      expect(text).not.toContain(internal)
    }
    expect(screen.queryByRole('button', { name: i18n.t('common.moreActions') })).toBeNull()
    expect(document.querySelector('[data-open-points-box], [data-open-points-done]')).toBeNull()
    expect(screen.queryByTestId('car-hero-cost-basis')).toBeNull()
  })

  // The page's shell names the car by its S-number; for the customer the topbar names the car instead.
  it('names the car, not its S-number, in the breadcrumb while it is on', async () => {
    const user = userEvent.setup()
    install()
    const crumbs: BreadcrumbSegment[][] = []
    renderWithProviders(
      <BreadcrumbProvider value={(segments) => crumbs.push(segments)}>
        <Routes>
          <Route path="/stock/:id" element={<StockDetailPage />} />
        </Routes>
      </BreadcrumbProvider>,
      { route: `/stock/${ID}` },
    )
    const last = () => crumbs.at(-1)?.at(-1)
    await waitFor(() => expect(last()).toBe('S-000927'))
    await user.click(await startButton())
    await screen.findByTestId('car-presentation')
    await waitFor(() => expect(last()).toBe('VW Golf GTI'))
    expect(JSON.stringify(crumbs.at(-1))).not.toContain('S-000927')
    await user.click(screen.getByRole('button', { name: i18n.t('stockList.customerView.end') }))
    await waitFor(() => expect(last()).toBe('S-000927'))
  })

  it('lasts for the session: the next car opens in it too', async () => {
    const user = userEvent.setup()
    install()
    renderPage()
    await user.click(await startButton())
    await screen.findByTestId('car-presentation')
    cleanup()

    install()
    renderPage()
    expect(await screen.findByTestId('car-presentation')).toBeInTheDocument()
  })

  it('opens «Übersicht» for a link to a tab the customer does not see', async () => {
    window.sessionStorage.setItem('dms.stock.customerView', '1')
    install()
    renderPage('?tab=wagenbuch')
    const view = await screen.findByTestId('car-presentation')
    expect(await within(view).findByTestId('presentation-overview')).toBeInTheDocument()
    expect(screen.getByRole('tab', { name: i18n.t('stockDetail.tabs.details') })).toHaveAttribute('aria-selected', 'true')
  })

  it('keeps the tab across the switch: «Technik & Ausstattung» stays open', async () => {
    const user = userEvent.setup()
    install()
    renderPage('?tab=technical')
    await user.click(await startButton())
    expect(await screen.findByTestId('configuration-technical-data')).toBeInTheDocument()
    expect(screen.getByTestId('where')).toHaveTextContent('tab=technical')
  })
})
