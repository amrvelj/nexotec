// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { screen, waitFor, within } from '@testing-library/react'
import i18n from '../../../../i18n'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { installFakeBackend, type FakeRoute } from '../../../../test/fakeBackend'
import { CODED_REFERENCE_ROUTES, configurationRead } from '../../../vehicle/test/configuratorFixtures'
import { DetailsTab } from './DetailsTab'
import type { StockItemRead } from '../../../../api/types'

// KAN-949 (E2E 2026-12-03, S-000004 / F-000004): the stock detail showed «Fahrzeug-ID» as a raw
// UUID; the mileage three times (hero, commercial card, configuration card); one date as
// two names for one date (hero and configuration card); and a
// button «Neu laden» under «Farben» that did not say what it reloads.

afterEach(async () => {
  await i18n.changeLanguage('de')
})

const NOW = '2026-10-01T09:00:00Z'
const VEHICLE_ID = '0193a4f2-7c1e-7d3a-9b2e-4f5a6b7c8d9e'
const ITEM: StockItemRead = {
  id: 's4', stockNumber: 'S-000004', vehicleLabel: 'Kia ProCeed 1.6 T-GDi GT', vin: 'U5YH2G1AAKL000949', vehicleId: VEHICLE_ID,
  condition: 'used', conditionChangeTargets: [], lifecycleStatus: 'in_stock', reservationState: 'none', ageingBucket: 'green',
  odometerKm: 48500, listPrice: '27900.00', effectivePrice: null, basePrice: null, bodyStyle: null,
  exteriorColour: null, firstRegistrationDate: '2020-09-02', inStockAt: NOW, leftStockAt: null, notForListingAt: null, notForListingBy: null, notForListingByLabel: null, isInvoiceable: true,
  locationId: null, locationLabel: null, notionalInputTaxAmount: null, notionalInputTaxApplicable: null,
  notionalInputTaxOverridden: false, notionalInputTaxRate: null, orderDate: null, expectedDelivery: null,
  pipelineRef: null, purchaseDate: null, purchaseInvoiceRef: null, purchasePrice: null, supplierIsVatRegistered: null,
  supplierContactId: null, supplierLabel: null, valuationRefAmount: null, valuationRefId: null, valuationRefSource: null,
  valuationRefValuedAt: null, createdAt: NOW, updatedAt: NOW, version: 1,
  configurationId: 'cfg-1',
}

const CONFIGURATION = configurationRead({ firstRegistrationDate: '2020-09-02', mileageKm: 48500, exteriorColour: 'Infra Red' })

const ROUTES: FakeRoute[] = [
  ...CODED_REFERENCE_ROUTES,
  { method: 'GET', match: /\/reference-data\/[a-z_]+$/, handler: () => ({ items: [], nextCursor: null }) },
  { method: 'GET', match: /^\/configurations\/cfg-1$/, handler: () => CONFIGURATION },
  { method: 'GET', match: new RegExp(`^/vehicle-mdm/${VEHICLE_ID}$`), handler: () => ({ id: VEHICLE_ID, vehicleNumber: 'F-000004' }) },
  { method: 'GET', match: new RegExp(`^/vehicle-mdm/${VEHICLE_ID}/odometer-readings$`), handler: () => [] },
]

function renderTab(item: StockItemRead = ITEM) {
  // KAN-1265 PR 14: «Übersicht» and «Technik & Ausstattung» together — a fact is said once across both.
  renderWithProviders(
    <>
      <DetailsTab part="overview" item={item} locale="de-CH" onSaveField={vi.fn()} onReload={vi.fn()} canReloadCatalogueDetails />
      <DetailsTab part="technical" item={item} locale="de-CH" onSaveField={vi.fn()} onReload={vi.fn()} canReloadCatalogueDetails />
    </>,
  )
}

describe('Stock detail — the vehicle record by its number (KAN-949)', () => {
  it('names the record F-000004 and links to it, never its id', async () => {
    installFakeBackend(ROUTES)
    renderTab()

    const link = await screen.findByRole('link', { name: 'F-000004' })
    expect(link).toHaveAttribute('href', `/vehicles/${VEHICLE_ID}`)
    expect(screen.getByTestId('vehicle-data-vehicleNumber')).toHaveTextContent(i18n.t('stockDetail.overview.vehicleData.vehicleNumber'))
    expect(screen.queryByText(VEHICLE_ID)).toBeNull()
  })

  it('a car without a record says so', async () => {
    installFakeBackend(ROUTES)
    renderTab({ ...ITEM, vehicleId: null })
    await screen.findByTestId('configuration-technical-data')
    expect(screen.queryByTestId('stock-detail-vehicle-link')).toBeNull()
  })
})

describe('Stock detail — each fact once, under one name (KAN-949)', () => {
  it('shows the mileage once, with its unit', async () => {
    installFakeBackend(ROUTES)
    renderTab()

    await screen.findByTestId('configuration-technical-data')
    expect(screen.getAllByText("48'500 km")).toHaveLength(1)
    expect(screen.getAllByText(i18n.t('stockDetail.spec.odometerKm'))).toHaveLength(1)
    expect(screen.queryByText('48500')).toBeNull()
  })

  it('names the first registration once, in the hero, and the configuration card leaves it out', async () => {
    installFakeBackend(ROUTES)
    renderTab()

    const card = await screen.findByTestId('configuration-technical-data')
    expect(screen.getAllByText('02.09.2020')).toHaveLength(1)
    expect(screen.getAllByText(i18n.t('stockDetail.spec.firstRegistrationDate'))).toHaveLength(1)
    expect(within(card).queryByText(i18n.t('configurator.summary.firstRegistration'))).toBeNull()
    // Anto, 2026-12-09 (1A): one German word for it everywhere.
    expect(i18n.t('stockDetail.spec.firstRegistrationDate')).toBe('Erstinverkehrsetzung')
  })

  it('«Neu laden» under the configuration says what it reloads, in every language', async () => {
    installFakeBackend(ROUTES)
    renderTab()

    await screen.findByTestId('configuration-technical-data')
    const reload = within(screen.getByTestId('catalogue-details-reload'))
    expect(reload.getByRole('button', { name: 'Katalogdaten neu laden' })).toBeInTheDocument()
    for (const lng of ['de', 'en', 'fr', 'it']) {
      await i18n.loadLanguages(lng)
      const fixed = i18n.getFixedT(lng)
      // Not the generic «Neu laden» an inline edit offers to re-read its record.
      expect(fixed('stockDetail.configuration.reloadDetails')).not.toBe(fixed('common.inlineEdit.reload'))
    }
    await waitFor(() => expect(screen.queryByText(/^Neu laden$/)).toBeNull())
  })
})
