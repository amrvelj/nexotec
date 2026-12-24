// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest'
import { screen, waitFor, within } from '@testing-library/react'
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
  id: 's1', stockNumber: 'ST-3330', vehicleLabel: 'VW Golf GTE', vin: 'WVWZZZ1KZ00000001', vehicleId: 'v1',
  plate: null, fuelType: 'plug_in_hybrid', transmission: 'automatic', powerPs: 245,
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
const UNKNOWN: StockItemRead = { ...ITEM, id: 's2', stockNumber: 'ST-3331', fuelType: null, transmission: null, powerPs: null }
const page = <T,>(items: T[]) => ({ items, nextCursor: null, total: items.length, totalIsEstimate: false })

const value = (listCode: string, valueCode: string, labelDe: string, sortOrder: number, active = true) => ({
  id: `${listCode}-${valueCode}`, listCode, valueCode, labelDe, labelFr: labelDe, labelIt: labelDe, labelEn: labelDe,
  sortOrder, active, version: 1, createdAt: NOW, updatedAt: NOW, createdBy: null, updatedBy: null,
})
const REFERENCE = [
  {
    match: /\/reference-data\/fuel_type$/,
    handler: () => ({
      items: [
        value('fuel_type', 'diesel', 'Diesel', 2),
        value('fuel_type', 'plug_in_hybrid', 'Plug-in-Hybrid', 1),
        value('fuel_type', 'lpg', 'Autogas', 3, false),
      ],
      nextCursor: null,
    }),
  },
  {
    match: /\/reference-data\/transmission$/,
    handler: () => ({ items: [value('transmission', 'automatic', 'Automat', 1)], nextCursor: null }),
  },
]

function headerNames(): string[] {
  return screen.getAllByRole('columnheader').map((h) => h.textContent ?? '')
}

// KAN-1321 (Anto, 22.12.2026, KAN-1205; «PS» 24.12.2026): Treibstoff, Getriebe and PS after
// «Kilometerstand», by default, labelled from the reference data; a car Vehicle knows none for shows «—».
describe('StockListPage — Treibstoff, Getriebe and PS (KAN-1321)', () => {
  it('shows the three after «Kilometerstand», in that order, with labels and a dash where unknown', async () => {
    installFakeBackend([
      ...REFERENCE,
      { match: /^\/inventory\/stock-items$/, handler: (): StockItemPage => page([ITEM, UNKNOWN]) },
    ])
    renderWithProviders(<StockListPage />, { route: '/stock' })
    await screen.findByText('ST-3330')

    const names = headerNames()
    const km = names.findIndex((n) => n.startsWith(i18n.t('stockList.columnsShort.odometerKm')))
    const at = (key: string) => names.findIndex((n) => n.startsWith(i18n.t(`stockList.columns.${key}`)))
    expect(km).toBeGreaterThanOrEqual(0)
    expect([at('fuelType'), at('transmission'), at('powerPs')]).toEqual([km + 1, km + 2, km + 3])
    for (const key of ['fuelType', 'transmission', 'powerPs']) {
      expect(screen.getByRole('columnheader', { name: new RegExp(`^${i18n.t(`stockList.columns.${key}`)}`) })).toHaveAttribute('aria-sort')
    }
    const known = within(screen.getByRole('row', { name: /ST-3330/ }))
    expect(await known.findByText('Plug-in-Hybrid')).toBeInTheDocument()
    expect(known.getByText('Automat')).toBeInTheDocument()
    expect(known.getByText('245')).toBeInTheDocument()
    const unknown = within(screen.getByRole('row', { name: /ST-3331/ }))
    expect(unknown.queryByText('Plug-in-Hybrid')).toBeNull()
    expect(unknown.queryByText('245')).toBeNull()
  })

  it('«Treibstoff» filters by ticking the list\'s active values, sent as the code', async () => {
    const backend = installFakeBackend([
      ...REFERENCE,
      { match: /^\/inventory\/stock-items$/, handler: (): StockItemPage => page([ITEM]) },
    ])
    renderWithProviders(<StockListPage />, { route: '/stock' })
    await screen.findByText('ST-3330')

    await userEvent.click(screen.getByRole('button', { name: i18n.t('common.gridToolbar.filter') }))
    await userEvent.click(await screen.findByRole('button', { name: new RegExp(`^${i18n.t('stockList.columns.fuelType')}`) }))
    const values = await screen.findByRole('group', { name: i18n.t('common.filterEditor.values') })
    // Active values only, in the list's order; the retired «Autogas» is not offered.
    expect(within(values).getAllByRole('checkbox').map((c) => c.closest('label')?.textContent)).toEqual([
      expect.stringContaining('Plug-in-Hybrid'),
      expect.stringContaining('Diesel'),
      '(leer)', // «Nur leere» as the set's empty member: a car Vehicle knows no fuel for
    ])
    await userEvent.click(within(values).getByRole('checkbox', { name: /Diesel/ }))

    await waitFor(() => {
      const calls = backend.callsTo(/^\/inventory\/stock-items$/, 'GET').filter((call) => call.params.get('limit') !== '1')
      expect(calls.at(-1)!.params.getAll('filter')).toEqual(['fuelType:equals:diesel'])
    })
  })
})
