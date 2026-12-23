// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest'
import { screen, within } from '@testing-library/react'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend } from '../../../test/fakeBackend'
import type { StockItemGroupRead, StockItemPage, StockItemRead } from '../../../api/types'
import { StockListPage } from './StockListPage'

// jsdom has no layout: render every row (the shim the columns tests use).
vi.mock('@tanstack/react-virtual', () => ({
  useVirtualizer: ({ count, estimateSize }: { count: number; estimateSize: () => number }) => {
    const size = estimateSize()
    return {
      getVirtualItems: () => Array.from({ length: count }, (_, index) => ({ index, key: index, start: index * size, size })),
      getTotalSize: () => count * size,
      measure: () => {},
    }
  },
}))

const NOW = '2026-10-01T09:00:00Z'
const ITEM: StockItemRead = {
  id: 's1', stockNumber: 'ST-3330', vehicleLabel: 'VW Golf GTI', vin: 'WVWZZZ1KZ00000001', vehicleId: 'v1',
  plate: 'ZH 123456',
  condition: 'used', conditionChangeTargets: [], lifecycleStatus: 'in_stock', reservationState: 'none', ageingBucket: 'green',
  odometerKm: 12500, listPrice: '42500.00', effectivePrice: '41900.50', basePrice: null, bodyStyle: null,
  exteriorColour: null, firstRegistrationDate: '2021-04-01', inStockAt: NOW, leftStockAt: null, notForListingAt: null, notForListingBy: null, notForListingByLabel: null, isInvoiceable: true,
  locationId: null, locationLabel: null, notionalInputTaxAmount: null, notionalInputTaxApplicable: null,
  notionalInputTaxOverridden: false, notionalInputTaxRate: null, orderDate: null,
  expectedDelivery: null, pipelineRef: null, purchaseDate: null, purchaseInvoiceRef: null,
  purchasePrice: null, supplierIsVatRegistered: null, supplierContactId: null, supplierLabel: null, valuationRefAmount: null,
  valuationRefId: null, valuationRefSource: null, valuationRefValuedAt: null, createdAt: NOW, updatedAt: NOW,
  version: 1,
}
const WITHOUT_PLATE: StockItemRead = { ...ITEM, id: 's2', stockNumber: 'ST-3331', vehicleId: null, plate: null }
const GROUP_ROW: StockItemGroupRead = {
  id: 'g-1', dealershipId: 'd-2', dealershipLabel: 'Garage Süd AG', stockNumber: 'S-00042',
  vin: 'WVWZZZ1KZAW000001', vehicleLabel: 'VW Golf 1.5 TSI', plate: 'BE 45', lifecycleStatus: 'in_stock',
  reservationState: 'none', condition: 'used', odometerKm: 42000, listPrice: '19900.00',
  firstRegistrationDate: '2021-03-01', updatedAt: NOW,
}
const page = <T,>(items: T[]) => ({ items, nextCursor: null, total: items.length, totalIsEstimate: false })

// KAN-1129 PR-4b (ADR-361; Anto, 2026-12-11: plates are shown wherever a car is) — the Stock grid
// shows each car's Kontrollschild by default, sortable from the served schema, and the group row
// shows it too.
describe('StockListPage — the Kontrollschild (KAN-1129 PR-4b)', () => {
  it('own stock: a default column that sorts, a car without a plate shows a dash', async () => {
    installFakeBackend([
      { match: /^\/inventory\/stock-items$/, handler: (): StockItemPage => page([ITEM, WITHOUT_PLATE]) },
    ])
    renderWithProviders(<StockListPage />, { route: '/stock' })
    await screen.findByText('ST-3330')

    const header = screen.getByRole('columnheader', { name: new RegExp(`^${i18n.t('stockList.columns.plate')}`, 'i') })
    expect(header).toHaveAttribute('aria-sort')
    expect(within(screen.getByRole('row', { name: /ST-3330/ })).getByText('ZH 123456')).toBeInTheDocument()
    expect(within(screen.getByRole('row', { name: /ST-3331/ })).queryByText('ZH 123456')).toBeNull()
  })

  it('group stock: the row shows the plate', async () => {
    installFakeBackend([
      { match: /^\/inventory\/groups\/mine\/stock-items$/, handler: () => page([GROUP_ROW]) },
      { match: /^\/inventory\/stock-items$/, handler: (): StockItemPage => page([]) },
    ])
    renderWithProviders(<StockListPage />, { route: '/stock?scope=group' })
    await screen.findByText('Garage Süd AG')

    expect(screen.getByRole('columnheader', { name: new RegExp(`^${i18n.t('stockList.columns.plate')}`, 'i') })).toBeInTheDocument()
    expect(within(screen.getByRole('row', { name: /S-00042/ })).getByText('BE 45')).toBeInTheDocument()
  })
})
