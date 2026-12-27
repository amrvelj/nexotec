// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest'
import { cleanup, screen, within } from '@testing-library/react'
import { semantic } from '@nexotec/ui-kit'
import i18n from '../../../../i18n'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { installFakeBackend } from '../../../../test/fakeBackend'
import { DetailsTab } from './DetailsTab'
import { CarPurchaseCard } from './CarPurchaseCard'
import type { StockItemRead } from '../../../../api/types'

// KAN-1265 PR 14b (Anto, 21.12.2026 and 27.12.2026, rulings ww, yy): «Übersicht» as the board draws it — two
// columns, «Fahrzeugdaten» left (the board's rows, then what the board does not draw), right one card for the
// purchase, «Einkauf · intern» (the board's rows, then today's) or «Einkauf · noch offen».

const NOW = '2026-12-27T09:00:00Z'
const BOUGHT = {
  id: 's1', stockNumber: 'S-000004', vehicleLabel: 'Skoda Kodiaq', vin: 'TMBJJ7NS0P8000001', vehicleId: null,
  condition: 'used', conditionChangeTargets: [], lifecycleStatus: 'in_stock', reservationState: 'none', ageingBucket: 'green',
  odometerKm: 48500, listPrice: '34900.00', effectivePrice: '33900.00', basePrice: null, bodyStyle: null,
  exteriorColour: 'Moon White', firstRegistrationDate: '2021-04-01', inStockAt: NOW, leftStockAt: null, notForListingAt: null,
  notForListingBy: null, notForListingByLabel: null, isInvoiceable: true, locationId: 'l1', locationLabel: 'Halle Nord',
  notionalInputTaxAmount: null, notionalInputTaxApplicable: false, notionalInputTaxOverridden: false, notionalInputTaxRate: null,
  orderDate: null, expectedDelivery: null, pipelineRef: null, purchaseDate: '2026-12-20', purchaseInvoiceRef: null,
  purchasePrice: '25000.00', supplierIsVatRegistered: true, supplierContactId: 'c1', supplierLabel: 'Garage Muster AG',
  valuationRefAmount: null, valuationRefId: null, valuationRefSource: null, valuationRefValuedAt: null, createdAt: NOW,
  updatedAt: NOW, version: 4, configurationId: null, landedCostTotal: '1200.00', costBasis: '28225.00', margin: '5675.00',
  marginPercent: '16.7', lastMfkDate: '2025-06-01', previousOwnerCount: 1, serviceBookComplete: true,
} as unknown as StockItemRead
const OPEN = {
  ...BOUGHT, vin: null, purchaseDate: null, purchasePrice: null, supplierIsVatRegistered: null, supplierContactId: null,
  supplierLabel: null, landedCostTotal: null, costBasis: null, margin: null, marginPercent: null, condition: 'new',
  lifecycleStatus: 'pipeline', firstRegistrationDate: null, odometerKm: null,
} as unknown as StockItemRead

function renderOverview(item: StockItemRead) {
  installFakeBackend([])
  renderWithProviders(<DetailsTab part="overview" item={item} locale="de-CH" onSaveField={vi.fn(async () => {})} onReload={vi.fn()} canRecordPurchase />)
}

function renderCard(item: StockItemRead, marginFiguresShown: boolean) {
  installFakeBackend([])
  renderWithProviders(
    <CarPurchaseCard item={item} locale="de-CH" marginFiguresShown={marginFiguresShown} canRecordPurchase onReload={vi.fn()} onStorno={vi.fn()} />,
  )
}

const rowIds = (container: HTMLElement) =>
  [...container.querySelectorAll('[data-testid^="vehicle-data-"]')].map((row) => row.getAttribute('data-testid')!.slice('vehicle-data-'.length))

describe('«Übersicht» as drawn (KAN-1265 PR 14b)', () => {
  it('has two columns: «Fahrzeugdaten» and «Fotos» left, the purchase card and «Verlauf» right', () => {
    installFakeBackend([])
    renderWithProviders(
      <DetailsTab part="overview" item={BOUGHT} locale="de-CH" onSaveField={vi.fn(async () => {})} onReload={vi.fn()} history={<div data-testid="the-history" />} />,
    )
    const main = screen.getByTestId('overview-main')
    const side = screen.getByTestId('overview-side')
    expect(within(main).getByTestId('car-vehicle-data')).toBeInTheDocument()
    expect(within(side).getByTestId('car-purchase-card')).toBeInTheDocument()
    // «Verlauf» under the purchase card.
    expect(side.lastElementChild).toBe(screen.getByTestId('the-history'))
  })

  it('lists the board\'s rows first, then the ones it does not draw (ruling ww)', () => {
    renderOverview(BOUGHT)
    expect(rowIds(screen.getByTestId('car-vehicle-data'))).toEqual([
      'identifier', 'plate', 'firstRegistration', 'odometer', 'exteriorColour', 'body', 'engine', 'gearboxDrive', 'lastMfk', 'location',
      'listPrice', 'vehicleLabel', 'vehicleNumber', 'stockNumber', 'daysInStock', 'previousOwners', 'serviceBook',
    ])
    expect(screen.getByTestId('vehicle-data-location')).toHaveTextContent('Halle Nord')
    expect(screen.getByTestId('vehicle-data-exteriorColour')).toHaveTextContent('Moon White')
  })

  // The three used-car facts are an Occasion's (Anto, 23.12.2026, KAN-1263), «Letzte MFK» among them.
  it('has no Occasion rows on a new car', () => {
    renderOverview(OPEN)
    const ids = rowIds(screen.getByTestId('car-vehicle-data'))
    expect(ids).not.toContain('lastMfk')
    expect(ids).not.toContain('previousOwners')
    expect(ids).not.toContain('serviceBook')
    expect(screen.getByTestId('vehicle-data-firstRegistration')).toHaveTextContent(i18n.t('stockDetail.hero.facts.newCar'))
  })
})

// ADR-104: a role that may not write the stock item reads «Fahrzeugdaten»; it edits none of its fields.
describe('«Fahrzeugdaten» for a reader (KAN-1265 PR 14b)', () => {
it('offers no inline edit of km, Listenpreis or Bezeichnung to a role that may not write the stock item', () => {
  installFakeBackend([])
  renderWithProviders(
    <DetailsTab part="overview" item={{ ...OPEN, configurationId: null } as StockItemRead} locale="de-CH" onSaveField={vi.fn(async () => {})} onReload={vi.fn()} canEditStockItem={false} />,
  )
  for (const id of ['odometer', 'listPrice', 'vehicleLabel']) {
    expect(within(screen.getByTestId(`vehicle-data-${id}`)).queryByRole('button', { name: /bearbeiten|erfassen|eintragen/i })).toBeNull()
  }
})
})

describe('«Einkauf · intern» (KAN-1265 PR 14b, ruling yy)', () => {
  it('shows the board\'s rows in its order, then today\'s', () => {
    renderCard(BOUGHT, true)
    const card = screen.getByTestId('car-purchase-card')
    expect(card).toHaveAttribute('data-purchase', 'bought')
    expect(card).toHaveTextContent(i18n.t('stockDetail.overview.purchase.titleBought'))
    const text = card.textContent ?? ''
    const order = [
      'Eingekauft am', '20.12.2026', 'Verkäufer', 'Garage Muster AG', '(MWST-pflichtig)', "CHF 25'000.00", 'Nebenkosten', "CHF 1'200.00",
      'Kostenbasis', "CHF 28'225.00", 'Marge', "CHF 5'675.00", i18n.t('stockDetail.purchase.notionalInputTax'), i18n.t('stockDetail.purchase.isInvoiceable'),
      i18n.t('stockDetail.purchase.storno.button'),
    ]
    const at = order.map((part) => text.indexOf(part))
    expect(at.every((index) => index >= 0)).toBe(true)
    expect([...at].sort((a, b) => a - b)).toEqual(at)
    expect(within(card).getByRole('link', { name: 'Garage Muster AG' })).toHaveAttribute('href', '/contacts/c1')
  })

  it('says why the rows do not add up for a VAT supplier: the cost basis is incl. VAT (KAN-1327)', () => {
    renderCard(BOUGHT, true)
    expect(screen.getByTestId('car-purchase-cost-basis-vat')).toHaveTextContent(i18n.t('stockDetail.overview.purchase.costBasisVatNote'))
    cleanup()
    renderCard({ ...BOUGHT, supplierIsVatRegistered: false } as StockItemRead, true)
    expect(screen.getByTestId('car-purchase-seller')).toHaveTextContent('(ohne MWST)')
    expect(screen.queryByTestId('car-purchase-cost-basis-vat')).toBeNull()
  })

  it('draws a positive margin green, as the hero does', () => {
    renderCard(BOUGHT, true)
    expect(screen.getByTestId('car-purchase-margin')).toHaveStyle({ color: semantic.success.text })
  })

  it('names a new car\'s seller «Lieferant»', () => {
    renderCard({ ...BOUGHT, condition: 'new' } as StockItemRead, true)
    expect(screen.getByTestId('car-purchase-card')).toHaveTextContent('Lieferant')
  })

  it('says «offen, kein Verkaufspreis» for a margin without a price, red for a loss', () => {
    renderCard({ ...BOUGHT, effectivePrice: null, margin: null, marginPercent: null } as StockItemRead, true)
    expect(screen.getByTestId('car-purchase-margin')).toHaveTextContent('offen, kein Verkaufspreis')
  })

  it('draws no cost basis or margin row for a reader not shown them; withheld figures read «—» (KAN-872)', () => {
    renderCard({ ...BOUGHT, purchasePrice: null, landedCostTotal: null, costBasis: null, margin: null } as StockItemRead, false)
    expect(screen.queryByTestId('car-purchase-cost-basis')).toBeNull()
    expect(screen.queryByTestId('car-purchase-margin')).toBeNull()
    expect(screen.getByTestId('car-purchase-price')).toHaveTextContent(/^—$/)
    expect(screen.getByTestId('car-purchase-landed-costs')).toHaveTextContent(/^—$/)
    // Every role sees the card.
    expect(screen.getByTestId('car-purchase-card')).toHaveTextContent('Eingekauft am')
  })
})

describe('«Einkauf · noch offen» (KAN-1265 PR 14b)', () => {
  it('holds the order, «Einkauf erfassen» and, for a reader shown them, when cost basis and margin come', () => {
    renderCard(OPEN, true)
    const card = screen.getByTestId('car-purchase-card')
    expect(card).toHaveAttribute('data-purchase', 'open')
    expect(card).toHaveTextContent(i18n.t('stockDetail.overview.purchase.titleOpen'))
    expect(within(card).getByTestId('order-card')).toBeInTheDocument()
    expect(card).toHaveTextContent(i18n.t('stockDetail.order.costLater'))
  })

  it('leaves out the cost-basis line for a reader not shown them', () => {
    renderCard(OPEN, false)
    expect(screen.getByTestId('car-purchase-card')).not.toHaveTextContent(i18n.t('stockDetail.order.costLater'))
  })
})
