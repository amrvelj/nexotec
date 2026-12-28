// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, screen } from '@testing-library/react'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { mirrorKey } from '../../../test/SignedIn'
import { installFakeBackend, readerSession, withheldSchemaRoute, type FakeRoute } from '../../../test/fakeBackend'
import type { SalesDealRead } from '../../../api/types'
import { SalesListPage } from './SalesListPage'

// KAN-872 PR-4 (ADR-370): «Offerten & Verträge» without the margin for a reader from whom the server
// withholds it; the customer's price stays.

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

const DEAL = {
  id: 'd-1', entityType: 'offer', number: 'O-26-0011', status: 'draft', offerId: 'o-1', offerNumber: 'O-26-0011', contactLabel: 'Didier Perrin',
  vehicleLabel: 'Skoda Octavia RS', vehicleChangedAt: null, grossPrice: '31900.00', margin: null, documentsCount: 0,
  createdAt: '2026-12-01T09:30:00Z', updatedAt: '2026-12-02T09:30:00Z',
} as unknown as SalesDealRead
const LIST: FakeRoute = {
  method: 'GET',
  match: /^\/sales\/deals$/,
  handler: () => ({ items: [DEAL], nextCursor: null, total: 1, totalIsEstimate: false }),
}
const headings = () => screen.getAllByRole('columnheader').map((h) => h.textContent)

afterEach(() => {
  cleanup()
  window.localStorage.clear()
})

describe('the sales list without prices (KAN-872)', () => {
  it('has no margin column, by default or in a layout that hides nothing, and keeps the price', async () => {
    window.localStorage.setItem(
      mirrorKey('dms.preferences.grid.sales.deals.list'),
      JSON.stringify({ schemaVersion: 1, sort: [], columnLayout: { order: ['number', 'margin'], hidden: [], widths: {}, pinnedLeft: [] } }),
    )
    const backend = installFakeBackend([readerSession({ stock: false, sales: false }), withheldSchemaRoute('/v1/sales/deals', ['margin']), LIST])
    renderWithProviders(<SalesListPage />, { route: '/sales?sort=margin:desc' })
    await screen.findByText('Didier Perrin')
    expect(headings()).not.toContain(i18n.t('salesList.columns.margin'))
    expect(headings()).toContain(i18n.t('salesList.columns.grossPrice'))
    // The address keeps its sort by the withheld figure; the list is not asked for it (422 field_withheld).
    expect(backend.callsTo(/^\/sales\/deals$/).map((call) => call.params.get('sort') ?? '').join()).not.toContain('margin')
  })

  it('has no margin column either while the served columns have not answered (KAN-946)', async () => {
    installFakeBackend([
      readerSession({ stock: false, sales: false }),
      { method: 'GET', match: /^\/sales\/deals\/grid-schema$/, handler: () => new Promise(() => {}) },
      LIST,
    ])
    renderWithProviders(<SalesListPage />, { route: '/sales' })
    await screen.findByRole('columnheader', { name: i18n.t('salesList.columns.contact') })
    expect(headings()).not.toContain(i18n.t('salesList.columns.margin'))
  })

  it('keeps the column for a reader with prices', async () => {
    installFakeBackend([LIST])
    renderWithProviders(<SalesListPage />, { route: '/sales' })
    await screen.findByText('Didier Perrin')
    expect(headings()).toContain(i18n.t('salesList.columns.margin'))
  })
})
