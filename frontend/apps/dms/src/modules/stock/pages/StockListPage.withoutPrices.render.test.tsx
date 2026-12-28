// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, screen, waitFor } from '@testing-library/react'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { mirrorKey } from '../../../test/SignedIn'
import { installFakeBackend, readerSession, withheldSchemaRoute, type FakeBackend } from '../../../test/fakeBackend'
import type { StockItemRead } from '../../../api/types'
import { StockListPage } from './StockListPage'

// KAN-872 PR-4 (ADR-348, ADR-370): a role reading Lager «ohne Preise» gets the list without its
// price columns, key figures and totals. Which ones is the served schema's word (`withheld`).

// jsdom has no layout: render every row.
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

const NOW = '2026-12-01T09:00:00Z'
const CAR = {
  id: 's1', stockNumber: 'S-000006', vehicleLabel: 'VW Golf VIII', vin: 'WVWZZZCDZMW123456', vehicleId: null, condition: 'used',
  conditionChangeTargets: [], lifecycleStatus: 'in_stock', reservationState: 'none', ageingBucket: 'green', daysInStock: 12,
  odometerKm: 42300, listPrice: '42700.00', effectivePrice: '27900.00', locationLabel: 'Bern', purchaseDate: '2026-12-01',
  purchasePrice: null, notionalInputTaxAmount: null, valuationRefAmount: null, costBasis: null, margin: null, marginPercent: null,
  createdAt: NOW, updatedAt: NOW, version: 1,
} as unknown as StockItemRead
const WITHHELD = ['purchasePrice', 'notionalInputTaxAmount', 'margin', 'valuationRefAmount']
const GRID_STORAGE_KEY = mirrorKey('dms.preferences.grid.stock.list')

const install = (): FakeBackend =>
  installFakeBackend([
    readerSession({ stock: false, sales: false, valuations: false }),
    withheldSchemaRoute('/v1/inventory/stock-items', WITHHELD),
    { match: /^\/inventory\/stock-items$/, handler: () => ({ items: [CAR], nextCursor: null, total: 1, totalIsEstimate: false }) },
    {
      match: /^\/inventory\/stock-items\/figures$/,
      handler: () => ({ vehicles: 1, stockValue: null, prices: '27900.00', averageDaysInStock: 12, overRedDays: 0, margin: null, marginPercent: null }),
    },
  ])

const headings = () => screen.getAllByRole('columnheader').map((h) => h.textContent?.trim() ?? '')
const column = (key: string) => i18n.t(`stockList.columns.${key}`)
const listCalls = (backend: FakeBackend) =>
  backend.callsTo(/^\/inventory\/stock-items$/, 'GET').filter((call) => call.params.get('limit') !== '1')

afterEach(() => {
  cleanup()
  window.localStorage.clear()
  window.sessionStorage.clear()
})

describe('the stock list without prices (KAN-872)', () => {
  it('draws no price column, no «Lagerwert», no «Marge» and no total of them', async () => {
    install()
    renderWithProviders(<StockListPage />, { route: '/stock' })
    await screen.findByText('S-000006')

    for (const key of ['purchasePrice', 'margin']) expect(headings().some((h) => h.startsWith(column(key))), key).toBe(false)
    // The price on the ad is no private figure: it stays, with its total.
    expect(headings().some((h) => h.startsWith(column('effectivePrice')))).toBe(true)
    const line = await screen.findByRole('group', { name: i18n.t('stockList.figures.label') })
    expect(line.textContent).toBe("Fahrzeuge 1·Preise CHF 27'900.00·Ø Tage 12·Über 120 T. 0")
    expect(screen.getAllByText("CHF 27'900.00").length).toBeGreaterThan(0)
  })

  it('a layout and a sort kept from before, naming a withheld figure, neither break the list nor reach the API', async () => {
    window.localStorage.setItem(
      GRID_STORAGE_KEY,
      JSON.stringify({
        schemaVersion: 1,
        sort: [{ field: 'purchasePrice', direction: 'desc' }],
        columnLayout: { order: ['stockNumber', 'purchasePrice', 'vehicle', 'effectivePrice'], hidden: [], widths: { purchasePrice: 140 }, pinnedLeft: [] },
      }),
    )
    const backend = install()
    const stored = [{ id: 'f1', fieldId: 'purchasePrice', type: 'number', condition: 'atLeast', value: 1000 }]
    renderWithProviders(<StockListPage />, { route: `/stock?sort=purchasePrice:desc&filters=${encodeURIComponent(JSON.stringify(stored))}` })
    await screen.findByText('S-000006')

    expect(headings().some((h) => h.startsWith(column('purchasePrice')))).toBe(false)
    await waitFor(() => expect(listCalls(backend).length).toBeGreaterThan(0))
    for (const call of listCalls(backend)) {
      expect(call.params.get('sort')).toBeNull()
      expect(call.params.getAll('filter')).toEqual([])
    }
  })

  // Lager «ohne Preise» with Verkauf «mit Preisen»: the margin is served, the purchase price is not (the looser setting decides).
  it.each([
    { reader: 'without prices in Verkauf', closed: { sales: false }, margin: false },
    { reader: 'with prices in Verkauf', closed: {}, margin: true },
  ] as const)('has no withheld column either while the served columns have not answered (KAN-946): a reader $reader', async ({ closed, margin }) => {
    installFakeBackend([
      readerSession({ stock: false, valuations: false, ...closed }),
      { match: /^\/inventory\/stock-items\/grid-schema$/, handler: () => new Promise(() => {}) },
    ])
    renderWithProviders(<StockListPage />, { route: '/stock' })
    await screen.findByRole('columnheader', { name: column('effectivePrice') })

    await waitFor(() => expect(headings().some((h) => h.startsWith(column('margin')))).toBe(margin))
    expect(headings().some((h) => h.startsWith(column('purchasePrice')))).toBe(false)
  })

  it('a reader with prices keeps both columns', async () => {
    installFakeBackend([
      { match: /^\/inventory\/stock-items$/, handler: () => ({ items: [CAR], nextCursor: null, total: 1, totalIsEstimate: false }) },
      { match: /figures$/, handler: () => ({ vehicles: 1, stockValue: null, prices: null, averageDaysInStock: null, overRedDays: 0, margin: null, marginPercent: null }) },
    ])
    renderWithProviders(<StockListPage />, { route: '/stock' })
    await screen.findByText('S-000006')
    for (const key of ['purchasePrice', 'margin']) expect(headings().some((h) => h.startsWith(column(key))), key).toBe(true)
    // Not known yet, never withheld: the figure stays, «–».
    expect((await screen.findByRole('group', { name: i18n.t('stockList.figures.label') })).textContent).toContain('Lagerwert –')
  })
})
