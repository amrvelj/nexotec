// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { mirrorKey } from '../../../test/SignedIn'
import { installFakeBackend, type FakeBackend } from '../../../test/fakeBackend'
import type { StockFiguresRead, StockItemPage, StockItemRead } from '../../../api/types'
import { StockListPage } from './StockListPage'

// KAN-1205 (UIR-02): the stock list on the new grid — the standard views as tabs with their counts,
// the key figures above it (folded from «Ansicht», kept per user), the totals row, Anto's columns
// (22.12.2026) and «Kundenansicht».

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

afterEach(() => window.sessionStorage.clear())

const NOW = '2026-12-01T09:00:00Z'
const car = (over: Partial<StockItemRead>): StockItemRead => ({
  id: 's1', stockNumber: 'S-000006', vehicleLabel: 'VW Golf VIII 1.5 eTSI Style DSG', vin: 'WVWZZZCDZMW123456', vehicleId: null,
  condition: 'used', conditionChangeTargets: [], lifecycleStatus: 'in_stock', reservationState: 'none', ageingBucket: 'green',
  daysInStock: 12, odometerKm: 42300, listPrice: '42700.00', effectivePrice: '27900.00', basePrice: null, bodyStyle: 'Limousine',
  exteriorColour: 'Delfingrau Metallic', firstRegistrationDate: '2021-03-15', inStockAt: NOW, leftStockAt: null, isInvoiceable: true,
  locationId: null, locationLabel: 'Bern', notionalInputTaxAmount: null, notionalInputTaxApplicable: false,
  notionalInputTaxOverridden: false, notionalInputTaxRate: null, orderDate: null, expectedDelivery: null, pipelineRef: null,
  purchaseDate: '2026-12-01', purchaseInvoiceRef: 'RE-2026-1205', purchasePrice: '21500.00', supplierIsVatRegistered: true,
  supplierContactId: null, supplierLabel: 'Test Lieferant AG', valuationRefAmount: null, valuationRefId: null,
  valuationRefSource: null, valuationRefValuedAt: null, plate: 'ZH 120522', createdAt: NOW, updatedAt: NOW, version: 1,
  costBasis: '21500.00', margin: '4309.07', marginPercent: '16.7',
  ...over,
}) as StockItemRead
const GOLF = car({})
const UNPRICED = car({
  id: 's2', stockNumber: 'S-000007', vehicleLabel: 'Audi A4 Avant', effectivePrice: null, vin: 'WAUZZZ8K0AA000007', margin: null,
  marginPercent: null,
})
// KAN-1363: two ordered cars, one with a sale price, one without.
const ORDERED_PRICED = car({
  id: 's3', stockNumber: 'S-000008', vehicleLabel: 'Škoda Enyaq 85', vin: null, lifecycleStatus: 'pipeline', inStockAt: null,
  daysInStock: null, ageingBucket: null, effectivePrice: '51900.00', purchaseDate: null, purchasePrice: null,
})
const ORDERED_UNPRICED = car({
  id: 's4', stockNumber: 'S-000009', vehicleLabel: 'Cupra Born', vin: null, lifecycleStatus: 'pipeline', inStockAt: null,
  daysInStock: null, ageingBucket: null, effectivePrice: null, purchaseDate: null, purchasePrice: null, margin: null, marginPercent: null,
})
const page = (items: StockItemRead[], total = items.length): StockItemPage => ({ items, nextCursor: null, total, totalIsEstimate: false })
const FIGURES: StockFiguresRead = {
  vehicles: 2, stockValue: '43000.00', prices: '27900.00', averageDaysInStock: 51, overRedDays: 1, margin: '4309.07',
  marginPercent: '16.7',
}

/** The list's own reads, apart from a tab's count (`limit=1`). */
const listCalls = (backend: FakeBackend) =>
  backend.callsTo(/^\/inventory\/stock-items$/, 'GET').filter((call) => call.params.get('limit') !== '1')

function stockBackend(figures: StockFiguresRead = FIGURES) {
  return installFakeBackend([
    {
      match: /^\/inventory\/stock-items$/,
      // A tab's count: «Ohne Preis» holds one car, «Lange an Lager» one, «Einkauf offen» none.
      handler: (req) => {
        if (req.params.get('limit') === '1') {
          const filter = req.params.get('filter')
          return page([], filter === null ? 2 : filter === 'purchaseDate:isEmpty' ? 0 : 1)
        }
        const filter = req.params.get('filter')
        if (filter === 'effectivePrice:isEmpty') return page([UNPRICED])
        // «Kundenansicht»'s own filter, as the server applies it: a price above zero.
        if (filter === 'effectivePrice:greaterThan:0') {
          return page([GOLF, UNPRICED, ORDERED_PRICED, ORDERED_UNPRICED].filter((c) => c.effectivePrice != null && Number(c.effectivePrice) > 0))
        }
        return page([GOLF, UNPRICED])
      },
    },
    { match: /^\/inventory\/stock-items\/figures$/, handler: () => figures },
  ])
}

const tab = (name: string) => screen.getByRole('button', { name: new RegExp(`^${name}(,|$)`) })

describe('StockListPage on the new grid (KAN-1205)', () => {
  it('shows the standard views as tabs with their counts; a tab applies its filter and is current', async () => {
    const backend = stockBackend()
    renderWithProviders(<StockListPage />, { route: '/stock' })
    await screen.findByText('S-000006')

    await waitFor(() => expect(tab('Alle')).toHaveAccessibleName('Alle, 2'))
    expect(tab('Einkauf offen')).toHaveAccessibleName('Einkauf offen, 0')
    expect(tab('Ohne Preis')).toHaveAccessibleName('Ohne Preis, 1')
    expect(tab('Lange an Lager')).toHaveAccessibleName('Lange an Lager, 1')
    expect(tab('Alle')).toHaveAttribute('aria-pressed', 'true')

    await userEvent.click(tab('Lange an Lager'))
    await waitFor(() => expect(listCalls(backend).at(-1)!.params.getAll('filter')).toEqual(['daysInStock:atLeast:121']))
    expect(tab('Lange an Lager')).toHaveAttribute('aria-pressed', 'true')
    expect(tab('Alle')).toHaveAttribute('aria-pressed', 'false')

    await userEvent.click(tab('Ohne Preis'))
    await waitFor(() => expect(listCalls(backend).at(-1)!.params.getAll('filter')).toEqual(['effectivePrice:isEmpty']))
    expect(await screen.findByRole('button', { name: i18n.t('common.gridToolbar.removeFilter', { field: i18n.t('stockList.columns.effectivePrice') }) })).toBeInTheDocument()
  })

  it('shows Anto’s columns in his order, Lagernr. and Fahrzeug first; the automatic ones while the width is unknown', async () => {
    stockBackend()
    renderWithProviders(<StockListPage />, { route: '/stock' })
    await screen.findByText('S-000006')

    const headings = screen.getAllByRole('columnheader').map((h) => h.textContent?.trim() ?? '')
    const key = (k: string) =>
      i18n.t(k === 'firstRegistrationDate' || k === 'odometerKm' ? `stockList.columnsShort.${k}` : `stockList.columns.${k}`)
    const expected = [
      'stockNumber', 'vehicle', 'condition', 'firstRegistrationDate', 'odometerKm', 'exteriorColour', 'lifecycleStatus',
      'reservationState', 'location', 'daysInStock', 'effectivePrice', 'margin', 'bodyStyle', 'listPrice', 'purchaseDate', 'purchasePrice', 'plate',
    ].map(key)
    const positions = expected.map((label) => headings.findIndex((h) => h.startsWith(label)))
    expect(positions.every((p) => p >= 0)).toBe(true)
    expect(positions).toEqual([...positions].sort((a, b) => a - b))
    // «Geändert» and the VIN left the default set; they stay one click away.
    expect(headings.some((h) => h.startsWith(key('changed')))).toBe(false)
    expect(headings.some((h) => h.startsWith(key('vin')))).toBe(false)
  })

  it('draws the key figures above the list and the totals row under it, over the whole list', async () => {
    const backend = stockBackend()
    renderWithProviders(<StockListPage />, { route: '/stock?q=golf' })
    await screen.findByText('S-000006')

    const line = await screen.findByRole('group', { name: i18n.t('stockList.figures.label') })
    expect(line.textContent).toBe(
      "Fahrzeuge 2·Lagerwert CHF 43'000.00·Preise CHF 27'900.00·Marge CHF 4'309.07 · 16.7 %·Ø Tage 51·Über 120 T. 1"
    )
    // The figures follow the list's search and filters.
    expect(backend.callsTo(/^\/inventory\/stock-items\/figures$/, 'GET').at(-1)!.params.get('q')).toBe('golf')
    expect(screen.getByText('2 Fzg.')).toBeInTheDocument()
    expect(screen.getByText('Ø 51')).toBeInTheDocument()
    // KAN-1322: the margin's sum and percent in the key figures and in the totals row under «Marge».
    expect(screen.getAllByText("CHF 4'309.07 · 16.7 %")).toHaveLength(2)
  })

  it('shows «Marge» first among the automatic columns: the server’s figure, «—» where there is none', async () => {
    stockBackend()
    renderWithProviders(<StockListPage />, { route: '/stock' })
    await screen.findByText('S-000006')
    const headings = screen.getAllByRole('columnheader').map((h) => h.textContent?.trim() ?? '')
    const margin = headings.findIndex((h) => h.startsWith(i18n.t('stockList.columns.margin')))
    expect(margin).toBe(headings.findIndex((h) => h.startsWith(i18n.t('stockList.columns.effectivePrice'))) + 1)
    const [golf, audi] = ['S-000006', 'S-000007'].map((n) => screen.getByText(n).closest('[role="row"]') as HTMLElement)
    expect(within(golf).getAllByRole('cell')[margin].textContent).toBe("CHF 4'309.07")
    expect(within(audi).getAllByRole('cell')[margin].textContent).toBe('—')
  })

  it('shows «–» for Lagerwert and Marge when the role reads Bestand without prices', async () => {
    stockBackend({ ...FIGURES, stockValue: null, margin: null, marginPercent: null })
    renderWithProviders(<StockListPage />, { route: '/stock' })
    const line = await screen.findByRole('group', { name: i18n.t('stockList.figures.label') })
    expect(line.textContent).toContain('Lagerwert –')
    expect(line.textContent).toContain('Marge –')
  })

  it('folds the key figures away from «Ansicht», and keeps the choice per user', async () => {
    const backend = stockBackend()
    renderWithProviders(<StockListPage />, { route: '/stock' })
    await screen.findByRole('group', { name: i18n.t('stockList.figures.label') })

    await userEvent.click(screen.getByRole('button', { name: i18n.t('common.gridToolbar.view') }))
    await userEvent.click(await screen.findByRole('switch', { name: new RegExp(i18n.t('stockList.figures.switch')) }))

    await waitFor(() => expect(screen.queryByRole('group', { name: i18n.t('stockList.figures.label') })).toBeNull())
    await waitFor(() => {
      const saved = backend.callsTo(/\/me\/preferences\/list:stock\.keyFigures$/, 'PUT').at(-1)
      expect(saved?.body).toMatchObject({ shown: false })
    })
  })
})

describe('«Kundenansicht» (KAN-1205)', () => {
  const start = () => screen.getByRole('button', { name: i18n.t('stockList.customerView.start') })

  it('lists only cars with a sale price with what a customer may see, searches only the car, and ends with one click', async () => {
    const backend = stockBackend()
    renderWithProviders(<StockListPage />, { route: `/stock?filters=${encodeURIComponent(JSON.stringify([{ id: 'p', fieldId: 'condition', type: 'select', condition: 'is', value: 'used' }]))}` })
    await screen.findByText('S-000006')
    await userEvent.click(start())

    expect(await screen.findByText(i18n.t('stockList.customerView.notice'))).toBeInTheDocument()
    await waitFor(() => {
      const call = listCalls(backend).at(-1)!
      // KAN-1363 (Anto, option C): every car with a sale price, in stock or ordered. The user's
      // internal filters are not applied.
      expect(call.params.getAll('filter')).toEqual(['effectivePrice:greaterThan:0'])
      expect(call.params.get('searchIn')).toBe('vehicle')
    })
    const headings = screen.getAllByRole('columnheader').map((h) => h.textContent?.trim() ?? '')
    for (const internal of ['purchasePrice', 'daysInStock', 'supplierName', 'plate', 'vin', 'listPrice', 'purchaseDate']) {
      expect(headings.some((h) => h.startsWith(i18n.t(`stockList.columns.${internal}`)))).toBe(false)
    }
    expect(headings.some((h) => h.startsWith(i18n.t('stockList.customerView.price')))).toBe(true)
    // No VIN under the car's name, no row menu, no key figures, no filters, one tab.
    expect(screen.queryByText(/WVWZZZCDZMW123456/)).toBeNull()
    expect(screen.queryByRole('button', { name: i18n.t('common.rowActions') })).toBeNull()
    expect(screen.queryByRole('group', { name: i18n.t('stockList.figures.label') })).toBeNull()
    expect(screen.queryByRole('button', { name: /^Filter/ })).toBeNull()
    expect(screen.queryByRole('button', { name: /^Ohne Preis/ })).toBeNull()
    expect(screen.getByPlaceholderText(i18n.t('stockList.customerView.searchPlaceholder'))).toBeInTheDocument()
    // KAN-1363: an ordered car with a price is listed; a car without one, in stock (S-000007) or
    // ordered (S-000009), is not.
    expect(screen.getByText('S-000008')).toBeInTheDocument()
    expect(screen.queryByText('S-000007')).toBeNull()
    expect(screen.queryByText('S-000009')).toBeNull()
    // KAN-1265 PR 14b (ruling zz): a row opens the car — its page in «Kundenansicht», the same switch.
    const golf = screen.getByText('S-000006').closest('[role="row"]') as HTMLElement
    expect(golf.querySelector(':scope > a.dg-row-link')?.getAttribute('href')).toMatch(/^\/stock\/[^/]+$/)

    await userEvent.click(screen.getByRole('button', { name: i18n.t('stockList.customerView.end') }))
    await waitFor(() => expect(listCalls(backend).at(-1)!.params.getAll('filter')).toEqual(['condition:is:used']))
    expect(await screen.findByRole('group', { name: i18n.t('stockList.figures.label') })).toBeInTheDocument()
  })

  it('lasts for the tab only, never stored with the user’s preferences', async () => {
    const backend = stockBackend()
    const { unmount } = renderWithProviders(<StockListPage />, { route: '/stock' })
    await screen.findByText('S-000006')
    await userEvent.click(start())
    await screen.findByText(i18n.t('stockList.customerView.notice'))
    unmount()

    // A reload in the same tab keeps it …
    renderWithProviders(<StockListPage />, { route: '/stock' })
    expect(await screen.findByText(i18n.t('stockList.customerView.notice'))).toBeInTheDocument()
    // … and no preference was written for it.
    expect(backend.callsTo(/\/me\/preferences\/.*customer/i, 'PUT')).toEqual([])
  })

  it('sorts in the URL only, leaving the seller’s own stored sort as it was', async () => {
    stockBackend()
    renderWithProviders(<StockListPage />, { route: '/stock' })
    await screen.findByText('S-000006')
    const stored = () => window.localStorage.getItem(mirrorKey('dms.preferences.grid.inventory.stock.list'))
    const before = stored()
    await userEvent.click(start())
    await screen.findByText(i18n.t('stockList.customerView.notice'))

    const header = screen.getByRole('columnheader', { name: new RegExp(i18n.t('stockList.columns.stockNumber'), 'i') })
    await userEvent.click(within(header).getByText(i18n.t('stockList.columns.stockNumber')))
    await waitFor(() => expect(header).toHaveAttribute('aria-sort', 'ascending'))
    expect(stored()).toBe(before)
  })

  it('is not offered on the group’s stock', async () => {
    installFakeBackend([
      { match: /^\/inventory\/groups\/mine\/stock-items$/, handler: () => ({ items: [], nextCursor: null, total: 0, totalIsEstimate: false }) },
    ])
    renderWithProviders(<StockListPage />, { route: '/stock?scope=group' })
    await screen.findByRole('button', { name: i18n.t('stockList.scope.group') })
    expect(screen.queryByRole('button', { name: i18n.t('stockList.customerView.start') })).toBeNull()
  })
})
