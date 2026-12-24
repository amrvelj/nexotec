// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, screen, within } from '@testing-library/react'
import i18n from '../../../../i18n'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { installFakeBackend } from '../../../../test/fakeBackend'
import { CODED_REFERENCE_ROUTES, configurationRead } from '../../../vehicle/test/configuratorFixtures'
import { DetailsTab } from './DetailsTab'
import type { ConfigurationOptionRead, ConfigurationRead, StockItemRead } from '../../../../api/types'

// KAN-1265 PR 9b (Anto, 24.12.2026, ruling s): an ordered new car (not yet bought, not a trade-in)
// shows «Bestellte Konfiguration» above the «Konfiguration» card, which stays as it is: the paid
// colour, then each selected option that costs extra with its price, then «Listenpreis CHF … inkl.
// MWST». Nothing paid on top of the variant, no card.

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

const option = (id: string, sequence: number, description: string, overrides: Partial<ConfigurationOptionRead> = {}): ConfigurationOptionRead => ({
  id, sequence, description, equipmentFeatures: [], isIncluded: false, isPackage: false, optionCode: null,
  optionGroup: null, price: '100.00', selected: true, variantOptionId: null, ...overrides,
})

const PAID = configurationRead({
  exteriorColour: 'Kings Red Metallic', exteriorColourSurcharge: '890.00',
  options: [
    option('o-heat', 2, 'Wärmepumpe', { price: '1450.00' }),
    option('o-tow', 1, 'Anhängevorrichtung', { price: '980.00' }),
    option('o-std', 3, 'LED-Scheinwerfer', { isIncluded: true }),
  ],
})

const t = (key: string) => i18n.t(key)
const title = () => screen.queryByText(t('stockDetail.orderedConfiguration.title'))

function renderTab(item: StockItemRead, configuration: ConfigurationRead = PAID) {
  installFakeBackend([
    ...CODED_REFERENCE_ROUTES,
    { method: 'GET', match: /^\/configurations\/cfg-1$/, handler: () => configuration },
  ])
  renderWithProviders(
    <DetailsTab item={item} locale="de-CH" onSaveField={vi.fn()} onReload={vi.fn()} onRecordPurchase={vi.fn()} canRecordPurchase marginFiguresShown />,
  )
}

afterEach(() => cleanup())

describe('DetailsTab — «Bestellte Konfiguration» of an ordered new car', () => {
  it('the paid colour, then the paid options in order, then the list price; the full card stays below', async () => {
    renderTab(ORDERED)

    const list = await screen.findByTestId('configuration-paid-extras')
    expect(title()).toBeInTheDocument()
    const rows = [...list.children].map((row) => row.textContent)
    expect(rows).toEqual([
      "Kings Red Metallic+ CHF 890.00",
      "Anhängevorrichtung+ CHF 980.00",
      "Wärmepumpe+ CHF 1'450.00",
      "Listenpreis CHF 54'900.00 inkl. MWST",
    ])
    expect(screen.getByText(t('stockDetail.configuration.title'))).toBeInTheDocument()
    expect(screen.getByTestId('configuration-summary-card')).toBeInTheDocument()
    const order = title()!.compareDocumentPosition(screen.getByTestId('configuration-summary-card'))
    expect(order & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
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

  it('shows none when nothing was paid on top of the variant', async () => {
    renderTab(ORDERED, configurationRead({ exteriorColour: 'Weiss', options: [option('o-std', 1, 'LED-Scheinwerfer', { isIncluded: true })] }))
    await screen.findByTestId('configuration-summary-card')
    expect(title()).not.toBeInTheDocument()
  })
})
