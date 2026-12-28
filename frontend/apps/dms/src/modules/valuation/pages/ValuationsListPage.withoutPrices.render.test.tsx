// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest'
import { cleanup, screen } from '@testing-library/react'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { mirrorKey } from '../../../test/SignedIn'
import { installFakeBackend, readerSession, withheldSchemaRoute } from '../../../test/fakeBackend'
import type { ValuationRead } from '../../../api/types'
import { ValuationsListPage } from './ValuationsListPage'

// KAN-872 PR-4 (ADR-370): the valuations list without its two values for a reader from whom the
// server withholds them.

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

const VALUATION = {
  id: 'val-1', valuationNumber: 'B-000001', status: 'valid', source: 'manual', contactLabel: 'Didier Perrin', vehicleMake: 'Skoda',
  vehicleModel: 'Octavia', mileage: 61000, finalOffer: null, providerValue: null, deductions: [], version: 1, validFrom: '2026-12-01',
  validUntil: '2026-12-31T22:59:59Z', usedAt: null, createdAt: '2026-12-01T09:30:00Z', updatedAt: '2026-12-02T09:30:00Z',
} as unknown as ValuationRead

afterEach(() => {
  cleanup()
  window.localStorage.clear()
})

it('the valuations list without prices has neither value column (KAN-872)', async () => {
  window.localStorage.setItem(
    mirrorKey('dms.preferences.grid.valuations.list'),
    JSON.stringify({ schemaVersion: 1, sort: [], columnLayout: { order: [], hidden: [], widths: {}, pinnedLeft: [] } }),
  )
  installFakeBackend([
    readerSession({ stock: false, sales: false, valuations: false }),
    withheldSchemaRoute('/v1/valuations', ['finalOffer', 'providerValue']),
    { method: 'GET', match: /^\/valuations$/, handler: () => ({ items: [VALUATION], nextCursor: null, total: 1, totalIsEstimate: false }) },
  ])
  renderWithProviders(<ValuationsListPage />, { route: '/valuations' })
  await screen.findByText('B-000001')
  const headings = screen.getAllByRole('columnheader').map((h) => h.textContent)
  expect(headings).not.toContain(i18n.t('valuationsList.columns.finalOffer'))
  expect(headings).not.toContain(i18n.t('valuationsList.columns.providerValue'))
  expect(headings).toContain(i18n.t('valuationsList.columns.mileage'))
})

it('nor while the served columns have not answered (KAN-946)', async () => {
  installFakeBackend([
    readerSession({ stock: false, sales: false, valuations: false }),
    { method: 'GET', match: /^\/valuations\/grid-schema$/, handler: () => new Promise(() => {}) },
    { method: 'GET', match: /^\/valuations$/, handler: () => ({ items: [VALUATION], nextCursor: null, total: 1, totalIsEstimate: false }) },
  ])
  renderWithProviders(<ValuationsListPage />, { route: '/valuations' })
  await screen.findByRole('columnheader', { name: i18n.t('valuationsList.columns.mileage') })
  expect(screen.getAllByRole('columnheader').map((h) => h.textContent)).not.toContain(i18n.t('valuationsList.columns.finalOffer'))
})
