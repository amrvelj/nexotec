// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest'
import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend } from '../../../test/fakeBackend'
import type { StockItemPage, StockItemRead } from '../../../api/types'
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
  id: 's1', stockNumber: 'ST-0926', vehicleLabel: 'VW Golf GTI', vin: 'WVWZZZ1KZ00000926', vehicleId: null,
  condition: 'used', conditionChangeTargets: [], lifecycleStatus: 'in_stock', reservationState: 'none', ageingBucket: 'amber',
  daysInStock: 1234, odometerKm: 12500, listPrice: null, effectivePrice: null, basePrice: null, bodyStyle: null,
  exteriorColour: null, firstRegistrationDate: null, inStockAt: NOW, leftStockAt: null, notForListingAt: null, notForListingBy: null, notForListingByLabel: null, isInvoiceable: true,
  locationId: null, locationLabel: null, notionalInputTaxAmount: null, notionalInputTaxApplicable: null,
  notionalInputTaxOverridden: false, notionalInputTaxRate: null, orderDate: null,
  expectedDelivery: null, pipelineRef: null, purchaseDate: null, purchaseInvoiceRef: null,
  purchasePrice: null, supplierIsVatRegistered: null, supplierContactId: null, supplierLabel: null, valuationRefAmount: null,
  valuationRefId: null, valuationRefSource: null, valuationRefValuedAt: null, createdAt: NOW, updatedAt: NOW,
  version: 1,
}

// KAN-926 (PRD-Stock FR-I-14): the days a car stands on the lot are a column of the grid.
describe('StockListPage — «Standtage» (KAN-926)', () => {
  it('shows the read’s daysInStock in its own column', async () => {
    installFakeBackend([{ match: /^\/inventory\/stock-items$/, handler: (): StockItemPage => ({ items: [ITEM], nextCursor: null, total: 1, totalIsEstimate: false }) }])
    renderWithProviders(<StockListPage />, { route: '/stock' })
    await screen.findByText('ST-0926')

    await userEvent.click(screen.getByRole('button', { name: i18n.t('common.columnPanel.trigger') }))
    const label = i18n.t('stockList.columns.daysInStock')
    await userEvent.click(screen.getByRole('checkbox', { name: new RegExp(`^${label}$`, 'i') }))

    const header = await screen.findByRole('columnheader', { name: new RegExp(label) })
    expect(header).toBeInTheDocument()
    const row = screen.getByText('ST-0926').closest('[role="row"]') as HTMLElement
    expect(within(row).getByText(/1.?234/)).toBeInTheDocument()
  })
})
