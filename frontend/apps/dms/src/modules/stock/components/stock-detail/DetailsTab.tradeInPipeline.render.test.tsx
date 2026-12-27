// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { screen, waitFor, within } from '@testing-library/react'
import { useAuth } from '../../../../auth/AuthContext'
import i18n from '../../../../i18n'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { installFakeBackend, readerSession, type FakeRoute } from '../../../../test/fakeBackend'
import { CODED_REFERENCE_ROUTES, configurationRead } from '../../../vehicle/test/configuratorFixtures'
import { DetailsTab } from './DetailsTab'
import type { StockItemRead } from '../../../../api/types'

// KAN-1065 — a trade-in arrives in Stock as a pipeline item when its contract
// is confirmed (`contract.confirmed` with a trade-in): its configuration and
// the contract's VIN (`tradeInVin`), no price, no VIN, km or first
// registration of its own (ADR-045). Its page showed «Nicht gesetzt» as the
// headline and «—» for first registration, km and VIN although the deal
// captured them. (KAN-1265 PR 14b: the headline is gone; the value is a row.) Anto, 2026-12-08, option A: the headline of a trade-in with
// no price is its trade-in value, captioned «Eintauschwert»; with no
// valuation there is no headline.

afterEach(async () => {
  await i18n.changeLanguage('de')
})

const NOW = '2026-12-07T09:00:00Z'
const TRADE_IN_VIN = 'SALYA2BX5KA000001'

const PIPELINE_TRADE_IN: StockItemRead = {
  id: 's5', stockNumber: 'S-000005', vehicleLabel: 'Land Rover Range Rover Velar', vin: null, vehicleId: null,
  condition: 'used', conditionChangeTargets: [], lifecycleStatus: 'pipeline', reservationState: 'none', ageingBucket: null,
  odometerKm: null, listPrice: null, effectivePrice: null, basePrice: null, bodyStyle: null,
  exteriorColour: null, firstRegistrationDate: null, inStockAt: null, leftStockAt: null, notForListingAt: null, notForListingBy: null, notForListingByLabel: null, isInvoiceable: false,
  locationId: null, locationLabel: null, notionalInputTaxAmount: null, notionalInputTaxApplicable: null,
  notionalInputTaxOverridden: false, notionalInputTaxRate: null, orderDate: null, expectedDelivery: null,
  pipelineRef: 'contract:c-2:trade_in', purchaseDate: null, purchaseInvoiceRef: null, purchasePrice: null,
  supplierIsVatRegistered: null, supplierContactId: null, supplierLabel: null, tradeInContactId: 'k-1',
  valuationRefAmount: '31500.00', valuationRefId: 'v-1', valuationRefSource: 'manual', valuationRefValuedAt: NOW,
  createdAt: NOW, updatedAt: NOW, version: 1, configurationId: 'cfg-1', tradeInVin: TRADE_IN_VIN,
}

/** Says when the session is there: before, no other module is read for anyone. */
function SessionReady() {
  return useAuth().loading ? null : <div>session ready</div>
}

function renderTab(item: StockItemRead, extra: FakeRoute[] = []) {
  const backend = installFakeBackend([
    ...extra,
    {
      method: 'GET',
      match: /^\/valuations\/v-1$/,
      handler: () => ({ id: 'v-1', mileage: 88000, vehicleFirstRegistration: '2017-05-03' }),
    },
    ...CODED_REFERENCE_ROUTES,
    { method: 'GET', match: /\/reference-data\//, handler: () => ({ items: [], nextCursor: null }) },
    {
      method: 'GET',
      match: /^\/configurations\/cfg-1$/,
      handler: () => configurationRead({ firstRegistrationDate: '2018-12-14', mileageKm: 92000, vin: null }),
    },
  ])
  renderWithProviders(
    <>
      <SessionReady />
      <DetailsTab part="overview" item={item} locale="de-CH" onSaveField={async () => {}} onReload={() => {}} />
    </>,
  )
  return backend
}

const specValue = (label: string) => {
  const term = screen.getAllByText(label)[0]
  return term.parentElement as HTMLElement
}

describe('DetailsTab — a trade-in pipeline item before its purchase (KAN-1065)', () => {
  // KAN-1265 PR 14b: the headline is gone (ruling ww); the trade-in value it said is in «Einkauf · noch offen»,
  // where the board puts what is known of the trade-in, never a row of «Fahrzeugdaten».
  it('shows the trade-in value in the purchase card, never «Nicht gesetzt»', async () => {
    renderTab(PIPELINE_TRADE_IN)
    const value = await screen.findByTestId('car-purchase-trade-in-value')
    expect(value).toHaveTextContent("CHF 31'500.00")
    const card = screen.getByTestId('car-purchase-card')
    expect(card).toHaveTextContent('Eintauschwert')
    expect(value).not.toHaveTextContent(i18n.t('common.notSet'))
    expect(screen.queryByTestId('vehicle-data-tradeInValue')).toBeNull()
    expect(screen.queryByTestId('stock-detail-headline')).toBeNull()
  })

  it('shows no trade-in value for a trade-in without a valuation', () => {
    renderTab({ ...PIPELINE_TRADE_IN, valuationRefAmount: null, valuationRefId: null, valuationRefSource: null, valuationRefValuedAt: null })
    expect(screen.queryByTestId('car-purchase-trade-in-value')).toBeNull()
  })

  it('shows first registration and km from the configuration and the trade-in VIN, marked', async () => {
    renderTab(PIPELINE_TRADE_IN)
    await waitFor(() => expect(specValue(i18n.t('stockDetail.spec.firstRegistrationDate'))).toHaveTextContent('14.12.2018'))
    expect(specValue(i18n.t('stockDetail.spec.odometerKm'))).toHaveTextContent(/92.000 km/)
    const vin = screen.getByTestId('stock-detail-trade-in-vin')
    expect(vin).toHaveTextContent(TRADE_IN_VIN)
    expect(within(vin).getByText('aus dem Eintausch')).toBeInTheDocument()
  })

  it("keeps the item's own values once it holds them", async () => {
    const backend = renderTab({ ...PIPELINE_TRADE_IN, vin: 'SALYA2BX5KA000009', odometerKm: 93000, firstRegistrationDate: '2018-12-15' })
    expect(specValue(i18n.t('stockDetail.spec.firstRegistrationDate'))).toHaveTextContent('15.12.2018')
    expect(specValue(i18n.t('stockDetail.spec.odometerKm'))).toHaveTextContent(/93.000 km/)
    expect(screen.queryByTestId('stock-detail-trade-in-vin')).toBeNull()
    expect(screen.getAllByText('SALYA2BX5KA000009').length).toBeGreaterThan(0)
    expect(backend).toBeTruthy()
  })

  it('says no trade-in value on a car that is no trade-in', () => {
    renderTab({ ...PIPELINE_TRADE_IN, pipelineRef: null, tradeInVin: null })
    expect(screen.queryByTestId('car-purchase-trade-in-value')).toBeNull()
  })

  it('a trade-in confirmed without a configuration takes first registration and km from its valuation', async () => {
    // Review finding: «from the configuration or the trade-in» — the trade-in's car is in its valuation.
    renderTab({ ...PIPELINE_TRADE_IN, configurationId: null })
    await waitFor(() => expect(specValue(i18n.t('stockDetail.spec.firstRegistrationDate'))).toHaveTextContent('03.05.2017'))
    expect(specValue(i18n.t('stockDetail.spec.odometerKm'))).toHaveTextContent(/88.000 km/)
  })

  it('KAN-872: a user who does not read Bewertungen is asked no valuation, and is told neither', async () => {
    const backend = renderTab({ ...PIPELINE_TRADE_IN, configurationId: null }, [readerSession({ valuations: null })])
    await screen.findByText('session ready')
    expect(specValue(i18n.t('stockDetail.spec.firstRegistrationDate'))).not.toHaveTextContent('03.05.2017')
    expect(specValue(i18n.t('stockDetail.spec.odometerKm'))).not.toHaveTextContent(/88.000 km/)
    expect(backend.callsTo(/^\/valuations/)).toHaveLength(0)
  })
})
