// @vitest-environment jsdom
import { act, createElement } from 'react'
import { describe, expect, it, vi } from 'vitest'
import { screen, waitFor } from '@testing-library/react'
import type { DataGridProps } from '@nexotec/ui-kit'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend } from '../../../test/fakeBackend'
import { api } from '../../../api/client'
import type { StockItemPage, StockItemRead } from '../../../api/types'
import { StockListPage } from './StockListPage'

// KAN-1567 — the tabs' counts (KAN-1205) reach the page only as their totals. The first write
// the server accepts marks every cached answer stale (KAN-993, `staleOnWrite`); without a
// `combine`, `useQueries` hands the page a new result on that stale flag and the whole grid
// renders once more. ContactsListPage's counts (KAN-1206) are the pattern.
//
// On TanStack Query 5.101 `useQueries` also tracks which result fields the page reads, so
// this test passed before the `combine` too (the page read only `data`). It stays as the
// guard: with the `combine` the page cannot come to depend on a stale or fetching flag.
// StrictMode, as main.tsx mounts the app.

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

const seen = vi.hoisted(() => ({ gridRenders: 0 }))

vi.mock('@nexotec/ui-kit', async (importOriginal) => {
  const kit = await importOriginal<typeof import('@nexotec/ui-kit')>()
  return {
    ...kit,
    DataGrid: (props: DataGridProps<StockItemRead>) => {
      seen.gridRenders += 1
      return createElement(kit.DataGrid<StockItemRead>, props)
    },
  }
})

const NOW = '2026-12-01T09:00:00Z'
const GOLF = {
  id: 's1', stockNumber: 'S-000006', vehicleLabel: 'VW Golf VIII', vin: 'WVWZZZCDZMW123456', vehicleId: null,
  condition: 'used', conditionChangeTargets: [], lifecycleStatus: 'in_stock', reservationState: 'none', ageingBucket: 'green',
  daysInStock: 12, odometerKm: 42300, listPrice: '42700.00', effectivePrice: '27900.00', basePrice: null, bodyStyle: null,
  exteriorColour: null, firstRegistrationDate: null, inStockAt: NOW, leftStockAt: null, isInvoiceable: true,
  locationId: null, locationLabel: null, notionalInputTaxAmount: null, notionalInputTaxApplicable: false,
  notionalInputTaxOverridden: false, notionalInputTaxRate: null, orderDate: null, expectedDelivery: null, pipelineRef: null,
  purchaseDate: '2026-12-01', purchaseInvoiceRef: null, purchasePrice: '21500.00', supplierIsVatRegistered: true,
  supplierContactId: null, supplierLabel: null, valuationRefAmount: null, valuationRefId: null,
  valuationRefSource: null, valuationRefValuedAt: null, plate: null, createdAt: NOW, updatedAt: NOW, version: 1,
  notForListingAt: null, notForListingBy: null, notForListingByLabel: null,
} as StockItemRead
const page = (items: StockItemRead[], total = items.length): StockItemPage => ({ items, nextCursor: null, total, totalIsEstimate: false })

describe('StockListPage — a write after the counts loaded renders no grid (KAN-1567)', () => {
  it('hands the page only the totals, so the stale flag of a write reaches no grid', async () => {
    const backend = installFakeBackend([
      { match: /^\/inventory\/stock-items$/, handler: (req) => (req.params.get('limit') === '1' ? page([], 1) : page([GOLF])) },
      { match: /^\/inventory\/stock-items\/figures$/, handler: () => ({ vehicles: 1, stockValue: '21500.00', prices: '27900.00', averageDaysInStock: 12, overRedDays: 0 }) },
      { match: /^\/kan1567-write$/, method: 'POST', handler: () => ({}) },
    ])
    const { queryClient } = renderWithProviders(<StockListPage />, { route: '/stock', strictMode: true })
    await screen.findByText('S-000006')
    // Every tab has its count: «Alle» and the three standard views.
    await waitFor(() => expect(screen.getByRole('button', { name: /^Alle, 1$/ })).toBeInTheDocument())
    await waitFor(() => expect(screen.getByRole('button', { name: /^Lange an Lager, 1$/ })).toBeInTheDocument())

    const before = seen.gridRenders
    // The counter sees the grid: the page rendered it while the list and the counts loaded.
    expect(before).toBeGreaterThan(0)
    // Any write the server accepts — here a stand-in for the first column toggle's preference save.
    await act(async () => {
      await api.post('/kan1567-write', {})
    })
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 20))
    })

    expect(backend.callsTo(/^\/kan1567-write$/, 'POST')).toHaveLength(1)
    // The write did mark every count stale (KAN-993): the stale flag reached no grid.
    expect(queryClient.getQueryCache().findAll({ queryKey: ['stock-items', 'view-count'] }).map((q) => q.state.isInvalidated)).toEqual([true, true, true, true])
    expect(seen.gridRenders).toBe(before)
  })
})
