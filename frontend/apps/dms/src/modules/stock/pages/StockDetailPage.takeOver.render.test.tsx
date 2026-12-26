// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { cleanup, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend } from '../../../test/fakeBackend'
import type { StockItemRead } from '../../../api/types'
import { StockDetailPage } from './StockDetailPage'

// KAN-1265 PR 12c (Anto, 26.12.2026, ruling ll): a take-over fact changed in the «Einkauf» card is sent alone to
// Stock's take-over PATCH under the car's version, and the card shows what the server answered.

const ID = 'st-bought'
const ITEM: StockItemRead = {
  id: ID, stockNumber: 'S-000004', vehicleLabel: 'Skoda Kodiaq', vin: 'TMBJJ7NS0P8000001', vehicleId: null,
  condition: 'used', conditionChangeTargets: [], lifecycleStatus: 'in_stock', reservationState: 'none', bodyStyle: null, exteriorColour: null,
  odometerKm: 48500, firstRegistrationDate: '2021-04-01', basePrice: null, listPrice: null, effectivePrice: null,
  notionalInputTaxApplicable: false, notionalInputTaxRate: null, notionalInputTaxAmount: null,
  notionalInputTaxOverridden: false, purchasePrice: '21500.00', purchaseDate: '2026-12-20', purchaseInvoiceRef: null,
  supplierContactId: null, supplierLabel: 'Hans Muster', supplierIsVatRegistered: false, orderDate: null, expectedDelivery: null,
  inStockAt: '2026-12-20T10:00:00Z', leftStockAt: null, notForListingAt: null, notForListingBy: null, notForListingByLabel: null, pipelineRef: null, locationId: null, locationLabel: null,
  valuationRefId: null, valuationRefSource: null, valuationRefAmount: null, valuationRefValuedAt: null,
  isInvoiceable: true, version: 4, createdAt: '2026-12-01T00:00:00Z', updatedAt: '2026-12-20T10:00:00Z',
  keyCount: 2, tyres: 'summer_mounted', takeOverCondition: null,
}

afterEach(() => cleanup())

describe('StockDetailPage — the «Einkauf» card changes a take-over fact (KAN-1265 PR 12c)', () => {
  it('sends the keys alone with If-Match and shows the answer', async () => {
    const user = userEvent.setup()
    let current: StockItemRead = ITEM
    const backend = installFakeBackend([
      { method: 'GET', match: new RegExp(`^/inventory/stock-items/${ID}$`), handler: () => current },
      { method: 'GET', match: new RegExp(`^/inventory/stock-items/${ID}/ledger-entries$`), handler: () => ({ items: [] }) },
      {
        method: 'PATCH',
        match: new RegExp(`^/inventory/stock-items/${ID}/take-over$`),
        handler: (req) => {
          current = { ...current, ...(req.body as Partial<StockItemRead>), version: current.version + 1 }
          return current
        },
      },
    ])
    renderWithProviders(
      <Routes>
        <Route path="/stock/:id" element={<StockDetailPage />} />
      </Routes>,
      { route: `/stock/${ID}` },
    )

    await user.click(await screen.findByRole('button', { name: i18n.t('stockDetail.purchase.title') }))
    const keysLabel = i18n.t('stockDetail.purchase.technical.keyCount')
    await user.click(screen.getByRole('button', { name: i18n.t('common.editField', { field: keysLabel }) }))
    const field = screen.getByRole('textbox', { name: keysLabel })
    await user.clear(field)
    await user.type(field, '1{Enter}')

    await waitFor(() => expect(backend.callsTo(new RegExp(`^/inventory/stock-items/${ID}/take-over$`), 'PATCH')).toHaveLength(1))
    const [call] = backend.callsTo(new RegExp(`^/inventory/stock-items/${ID}/take-over$`), 'PATCH')
    expect(call.body).toEqual({ keyCount: 1 })
    expect(call.headers.get('If-Match')).toBe('4')
    await waitFor(() =>
      expect(screen.getByRole('button', { name: i18n.t('common.editField', { field: keysLabel }) })).toHaveTextContent('1'),
    )
  })
})
