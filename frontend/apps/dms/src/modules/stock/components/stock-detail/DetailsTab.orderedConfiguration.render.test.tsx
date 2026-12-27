// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, screen, within } from '@testing-library/react'
import i18n from '../../../../i18n'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { installFakeBackend } from '../../../../test/fakeBackend'
import { CODED_REFERENCE_ROUTES, configurationRead } from '../../../vehicle/test/configuratorFixtures'
import { DetailsTab } from './DetailsTab'
import type { ConfigurationRead, StockItemRead } from '../../../../api/types'

// KAN-1265 PR 9b (Anto, 24.12.2026, ruling s): an ordered new car (not yet bought, not a trade-in)
// shows «Bestellte Konfiguration» above the «Konfiguration» card, which stays as it is: the server's
// price lines, the ones an offer itemises (ruling t, ADR-417) — the colours and the rims first, then
// the options, a credit as «− CHF …» — then «Listenpreis CHF … inkl. MWST». None, no card.

const NOW = '2026-11-01T09:00:00Z'
const ORDERED: StockItemRead = {
  id: 's1', stockNumber: 'S-000314', vehicleLabel: 'VW ID.4 Pro', vin: null, vehicleId: null,
  condition: 'new', conditionChangeTargets: [], lifecycleStatus: 'pipeline', reservationState: 'none', ageingBucket: null,
  odometerKm: null, listPrice: '54900.00', effectivePrice: null, basePrice: null, bodyStyle: null,
  exteriorColour: null, firstRegistrationDate: null, inStockAt: null, leftStockAt: null, notForListingAt: null, notForListingBy: null, notForListingByLabel: null, isInvoiceable: false,
  locationId: null, locationLabel: null, notionalInputTaxAmount: null, notionalInputTaxApplicable: null,
  notionalInputTaxOverridden: false, notionalInputTaxRate: null, orderDate: null, expectedDelivery: null,
  orderedFromContactId: null, orderedFromLabel: null,
  pipelineRef: null, purchaseDate: null, purchaseInvoiceRef: null, purchasePrice: null, supplierIsVatRegistered: null,
  supplierContactId: null, supplierLabel: null, valuationRefAmount: null, valuationRefId: null, valuationRefSource: null,
  valuationRefValuedAt: null, configurationId: 'cfg-1', createdAt: NOW, updatedAt: NOW, version: 4,
}

type PriceLine = NonNullable<ConfigurationRead['priceLines']>[number]
const line = (kind: PriceLine['kind'], label: string, price: string, labels: PriceLine['labels'] = {}): PriceLine => ({
  kind, code: null, label, price, labels,
})

// The server's lines (`configuration_host.price_lines`), in its order: the options, then the surcharges.
const PAID = configurationRead({
  priceLines: [
    line('option', 'Anhängevorrichtung', '980.00', { de: 'Anhängevorrichtung', fr: 'Dispositif d’attelage' }),
    line('option', 'Wärmepumpe', '1450.00'),
    line('exterior_colour', 'Kings Red Metallic', '890.00'),
    line('interior_colour', 'Leder Schwarz', '1200.00'),
    line('wheels', '19 Zoll Stahl', '-300.00'),
  ],
})

const t = (key: string) => i18n.t(key)
const title = () => screen.queryByText(t('stockDetail.orderedConfiguration.title'))

function renderTab(item: StockItemRead, configuration: ConfigurationRead = PAID) {
  installFakeBackend([
    ...CODED_REFERENCE_ROUTES,
    { method: 'GET', match: /^\/configurations\/cfg-1$/, handler: () => configuration },
  ])
  // KAN-1265 PR 14a: «Übersicht» and «Technik & Ausstattung» side by side, so a test says which tab holds what.
  renderWithProviders(
    <>
      <div data-testid="overview-tab">
        <DetailsTab part="overview" item={item} locale="de-CH" onSaveField={vi.fn()} onReload={vi.fn()} canRecordPurchase marginFiguresShown />
      </div>
      <div data-testid="technical-tab">
        <DetailsTab part="technical" item={item} locale="de-CH" onSaveField={vi.fn()} onReload={vi.fn()} canRecordPurchase marginFiguresShown />
      </div>
    </>,
  )
}

afterEach(() => cleanup())

describe('DetailsTab — «Bestellte Konfiguration» of an ordered new car', () => {
  it('the colours and the rims, then the options in the server\'s order, then the list price, on «Übersicht»; the full card on «Technik & Ausstattung»', async () => {
    renderTab(ORDERED)

    const list = await screen.findByTestId('configuration-paid-extras')
    expect(title()).toBeInTheDocument()
    const rows = [...list.children].map((row) => row.textContent)
    expect(rows).toEqual([
      "Kings Red Metallic+ CHF 890.00",
      "Leder Schwarz+ CHF 1'200.00",
      "19 Zoll Stahl− CHF 300.00",
      "Anhängevorrichtung+ CHF 980.00",
      "Wärmepumpe+ CHF 1'450.00",
      "Listenpreis CHF 54'900.00 inkl. MWST",
    ])
    // Ruling (s): the options appeared twice until PR 14 — now once per tab.
    expect(within(screen.getByTestId('overview-tab')).getByTestId('configuration-paid-extras')).toBe(list)
    expect(within(screen.getByTestId('overview-tab')).queryByTestId('configuration-summary-card')).not.toBeInTheDocument()
    expect(within(screen.getByTestId('technical-tab')).getByTestId('configuration-summary-card')).toBeInTheDocument()
    expect(within(screen.getByTestId('technical-tab')).queryByTestId('configuration-paid-extras')).not.toBeInTheDocument()
  })

  it('leaves the list price out while the car has none', async () => {
    renderTab({ ...ORDERED, listPrice: null })
    const list = await screen.findByTestId('configuration-paid-extras')
    expect(within(list).queryByText(/Listenpreis/)).not.toBeInTheDocument()
  })

  it.each([
    ['a bought car', { ...ORDERED, purchaseDate: '2026-12-01', purchasePrice: '41000.00' }],
    ['a trade-in', { ...ORDERED, pipelineRef: 'contract:c-1:trade_in' }],
    ['a used car', { ...ORDERED, condition: 'used' as const }],
  ])('shows none on %s', async (_name, item) => {
    renderTab(item)
    await screen.findByTestId('configuration-summary-card')
    expect(title()).not.toBeInTheDocument()
    expect(screen.queryByTestId('configuration-paid-extras')).not.toBeInTheDocument()
  })

  it('names an option in the reader\'s language', async () => {
    await i18n.changeLanguage('fr')
    try {
      renderTab(ORDERED)
      const list = await screen.findByTestId('configuration-paid-extras')
      expect(list).toHaveTextContent('Dispositif d’attelage')
      expect(list).not.toHaveTextContent('Anhängevorrichtung')
    } finally {
      await i18n.changeLanguage('de')
    }
  })

  it('shows none when nothing was paid on top of the variant', async () => {
    renderTab(ORDERED, configurationRead({ exteriorColour: 'Weiss', priceLines: [] }))
    await screen.findByTestId('configuration-summary-card')
    expect(title()).not.toBeInTheDocument()
  })
})
