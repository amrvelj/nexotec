// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { cleanup, screen } from '@testing-library/react'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend } from '../../../test/fakeBackend'
import type { StockItemRead } from '../../../api/types'
import { StockDetailPage } from './StockDetailPage'

// KAN-1129 (ADR-361): the stock detail's header shows the car's current Kontrollschild — the one
// `StockItemRead.plate` carries, read in the caller's group's register — named in the user's
// language; a car without one shows none.

const ID = 'st-plate'
const ITEM: StockItemRead = {
  id: ID, stockNumber: 'S-000007', vehicleLabel: 'Skoda Octavia 2020', vin: 'TMBJJ7NE5L0123456', vehicleId: null,
  condition: 'used', conditionChangeTargets: [], lifecycleStatus: 'in_stock', reservationState: 'none', bodyStyle: null, exteriorColour: null,
  odometerKm: null, firstRegistrationDate: null, basePrice: null, listPrice: null, effectivePrice: null,
  notionalInputTaxApplicable: null, notionalInputTaxRate: null, notionalInputTaxAmount: null,
  notionalInputTaxOverridden: false, purchasePrice: null, purchaseDate: null, purchaseInvoiceRef: null,
  supplierContactId: null, supplierLabel: null, supplierIsVatRegistered: null, orderDate: null, expectedDelivery: null,
  inStockAt: '2026-03-02T10:00:00Z', leftStockAt: null, notForListingAt: null, notForListingBy: null, notForListingByLabel: null, pipelineRef: null, locationId: null, locationLabel: null,
  valuationRefId: null, valuationRefSource: null, valuationRefAmount: null, valuationRefValuedAt: null,
  isInvoiceable: true, version: 4, createdAt: '2026-03-01T00:00:00Z', updatedAt: '2026-10-08T12:00:00Z',
}

function renderItem(item: StockItemRead) {
  installFakeBackend([
    { method: 'GET', match: new RegExp(`^/inventory/stock-items/${ID}$`), handler: () => item },
    { method: 'GET', match: new RegExp(`^/inventory/stock-items/${ID}/ledger-entries$`), handler: () => ({ items: [] }) },
  ])
  renderWithProviders(
    <Routes>
      <Route path="/stock/:id" element={<StockDetailPage />} />
    </Routes>,
    { route: `/stock/${ID}` },
  )
}

afterEach(async () => {
  cleanup()
  await i18n.changeLanguage('de')
})

const NAME = { de: 'Kontrollschild', fr: 'Plaque', it: 'Targa', en: 'Plate' } as const

describe('StockDetailPage — the Kontrollschild in the header (KAN-1129)', () => {
  for (const lng of ['de', 'fr', 'it', 'en'] as const) {
    it(`shows the car's current plate, named (${lng})`, async () => {
      await i18n.changeLanguage(lng)
      renderItem({ ...ITEM, vehicleId: 'veh-1', plate: 'ZH 123456' })

      const plate = await screen.findByTestId('stock-header-plate')
      expect(plate).toHaveTextContent('ZH 123456')
      expect(plate).toHaveAttribute('title', NAME[lng])
      expect(plate).toHaveAttribute('aria-label', `${NAME[lng]} ZH 123456`)
    })
  }

  it('shows no plate for a car without one', async () => {
    renderItem({ ...ITEM, plate: null })

    // KAN-1265: the header's badges are the car page's (CarBadges), drawn once the car has loaded.
    expect(await screen.findByTestId('car-badges')).toHaveTextContent(i18n.t('stockEnums.reservationState.none'))
    expect(screen.queryByTestId('stock-header-plate')).toBeNull()
  })
})
