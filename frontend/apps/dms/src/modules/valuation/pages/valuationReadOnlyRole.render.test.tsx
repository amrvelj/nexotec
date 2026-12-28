// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { ALL_GATED_CAPABILITIES, installFakeBackend, readerSession } from '../../../test/fakeBackend'
import { CREATE_REQUEST_STATE } from '../../../shared/createRequest'
import type { ValuationRead } from '../../../api/types'
import { ValuationDetailPage } from './ValuationDetailPage'
import { ValuationsListPage } from './ValuationsListPage'

// KAN-1649 (ADR-104) — a role that reads valuations and may not write them (`valuations`: the
// auditor, parts) was offered «Neu bewerten», «Als verwendet markieren» and «Bewertung erstellen».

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
  id: 'val-1', valuationNumber: 'B-000009', status: 'valid', source: 'manual', hasSignedContract: true,
  contactId: null, contactLabel: null, vehicleId: null, vehicleMake: 'VW', vehicleModel: 'Golf', vehicleTrim: null,
  vehicleVin: 'WVWZZZ1KZAW928001', usedAt: null, finalOffer: '12000.00', deductions: [], version: 2,
  validFrom: '2026-12-01', validUntil: '2026-12-31T00:00:00Z', vehicleFirstRegistration: null,
  createdAt: '2026-12-01T00:00:00Z', updatedAt: '2026-12-01T00:00:00Z',
} as unknown as ValuationRead

const t = (key: string) => i18n.t(key)
const button = (key: string) => screen.queryByRole('button', { name: t(key) })
const without = (...rights: string[]) => ALL_GATED_CAPABILITIES.filter((c) => !rights.includes(c))

function detail(writable: string[], over: Partial<ValuationRead> = {}) {
  installFakeBackend([
    readerSession({}, { writableCapabilities: writable }),
    { method: 'GET', match: /^\/valuations\/val-1$/, handler: () => ({ ...VALUATION, ...over }) },
  ])
  renderWithProviders(
    <Routes>
      <Route path="/valuations/:id" element={<ValuationDetailPage />} />
    </Routes>,
    { route: '/valuations/val-1' },
  )
  return screen.findByText('B-000009')
}

function list(writable: string[], rows: ValuationRead[], routeState?: unknown) {
  installFakeBackend([
    readerSession({}, { writableCapabilities: writable }),
    { method: 'GET', match: /^\/valuations$/, handler: () => ({ items: rows, nextCursor: null, total: rows.length, totalIsEstimate: false }) },
  ])
  renderWithProviders(
    <Routes>
      <Route path="/valuations" element={<ValuationsListPage />} />
    </Routes>,
    { route: '/valuations', routeState },
  )
}

const menuLabels = () => screen.getAllByRole('menuitem').map((item) => item.textContent ?? '')

describe('a valuation read by a role that may not write valuations (KAN-1649)', () => {
  it('offers «Neu bewerten» and «Als verwendet markieren» with the right', async () => {
    await detail(['valuations'])
    expect(button('valuationDetail.actions.revalue')).not.toBeNull()
    await userEvent.click(screen.getByRole('button', { name: t('common.moreActions') }))
    await waitFor(() => expect(menuLabels().join()).toContain(t('valuationDetail.actions.markUsed')))
  })

  it('has no button and no empty «⋯» for the auditor', async () => {
    await detail([])
    expect(button('valuationDetail.actions.revalue')).toBeNull()
    expect(button('valuationDetail.actions.createOffer')).toBeNull()
    expect(button('common.moreActions')).toBeNull()
  })

  it('keeps «Kontakt öffnen» in the menu, which only reads', async () => {
    await detail([], { contactId: 'c1', contactLabel: 'Didier Perrin' })
    await userEvent.click(screen.getByRole('button', { name: t('common.moreActions') }))
    await waitFor(() => expect(menuLabels()).toEqual([t('valuationDetail.actions.openContact')]))
  })

  it('offers a role with one of the two rights only its own action', async () => {
    await detail(without('valuations', 'valuation_use_reversal'))
    expect(button('valuationDetail.actions.createOffer')).not.toBeNull()
    expect(button('valuationDetail.actions.revalue')).toBeNull()
  })
})

describe('the list of valuations (KAN-1649)', () => {
  it('leaves «Als verwendet markieren» out of the row menu without the right', async () => {
    list([], [VALUATION])
    await screen.findByText('B-000009')
    await userEvent.click(screen.getByRole('button', { name: t('common.rowActionsLabel') }))
    await waitFor(() => expect(menuLabels()[0]).toBe(t('valuationsList.rowActions.open')))
    expect(menuLabels().join()).not.toContain(t('valuationDetail.actions.markUsed'))
  })

  it.each([
    ['both rights', ALL_GATED_CAPABILITIES, true],
    ['no `valuations`', without('valuations'), false],
    ['no `configurations`', without('configurations'), false],
    ['neither', [] as string[], false],
  ])('«Bewertung erstellen» asks what «+ Neu» asks: %s', async (_name, writable, offered) => {
    list(writable, [])
    // The list is empty, so the button stands in the header and in the empty state.
    await screen.findByText(t('valuationsList.emptyState.title'))
    expect(screen.queryAllByRole('button', { name: t('valuationsList.newValuation') })).toHaveLength(offered ? 2 : 0)
  })

  it('opens no flow for a request the role may not make', async () => {
    list(without('configurations'), [], CREATE_REQUEST_STATE)
    await screen.findByText(t('valuationsList.emptyState.title'))
    expect(screen.queryByRole('dialog')).toBeNull()
  })
})
