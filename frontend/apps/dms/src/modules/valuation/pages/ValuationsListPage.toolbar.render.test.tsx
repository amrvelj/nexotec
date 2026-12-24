// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend, type FakeBackend } from '../../../test/fakeBackend'
import { seedSavedView } from '../../../test/savedViewUrl'
import type { ValuationRead } from '../../../api/types'
import { ValuationsListPage } from './ValuationsListPage'

// KAN-1207 (UIR-04, ADR-377): the valuations list on the toolbar line — the queues it had as chips
// (Alle, Gültig, Läuft ab, Abgelaufen, Ohne Kontakt, Meine) are tabs with their counts, one current at
// a time, in the URL as before (`chip=…`); own views remember their tab (ADR-416).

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
  id: 'val-1', valuationNumber: 'B-000001', status: 'valid', source: 'manual', hasSignedContract: false,
  contactId: null, contactLabel: 'Didier Perrin', vehicleId: null, vehicleMake: 'Skoda', vehicleModel: 'Octavia',
  vehicleTrim: 'RS', vehicleVin: null, vehicleFirstRegistration: null, vehiclePlate: null, mileage: 61000,
  finalOffer: '14500.00', providerValue: null, note: null, deductions: [], version: 1, validFrom: '2026-12-01',
  validUntil: '2026-12-31T22:59:59Z', usedAt: null, createdAt: '2026-12-01T09:30:00Z', updatedAt: '2026-12-02T09:30:00Z',
  configurationLabel: null,
} as unknown as ValuationRead

const COUNTS: Record<string, number> = { all: 12, valid: 7, expiring_soon: 2, expired: 4, unattached: 3, mine: 5 }
const VIEWS = ['all', 'valid', 'expiring_soon', 'expired', 'unattached', 'mine'] as const

const listCalls = (backend: FakeBackend) => backend.callsTo(/^\/valuations$/, 'GET').filter((c) => c.params.get('limit') !== '1')

function backendWithCounts() {
  return installFakeBackend([
    {
      match: /^\/valuations$/,
      handler: (req) =>
        req.params.get('limit') === '1'
          ? { items: [], nextCursor: null, total: COUNTS[req.params.get('chip') ?? 'all'], totalIsEstimate: false }
          : { items: [VALUATION], nextCursor: null, total: 1, totalIsEstimate: false },
    },
  ])
}

const tab = (key: (typeof VIEWS)[number]) =>
  screen.getByRole('button', { name: new RegExp(`^${i18n.t(`valuationsList.views.${key}`)}(,|$)`) })

afterEach(() => window.localStorage.clear())

describe('ValuationsListPage — the toolbar line (KAN-1207)', () => {
  it('shows the six queues as tabs with their counts; «Alle» is current; the old panels are gone', async () => {
    backendWithCounts()
    renderWithProviders(<ValuationsListPage />, { route: '/valuations' })
    await screen.findByText('B-000001')
    for (const key of VIEWS) {
      await waitFor(() => expect(tab(key).textContent).toContain(String(COUNTS[key])))
    }
    expect(tab('all')).toHaveAttribute('aria-pressed', 'true')
    expect(screen.queryByRole('button', { name: i18n.t('common.columnPanel.trigger') })).toBeNull()
    expect(screen.getByRole('button', { name: i18n.t('common.gridToolbar.view') })).toBeInTheDocument()
  })

  it('a tab sends its queue, lives in the URL as before and is the current one', async () => {
    const user = userEvent.setup()
    const backend = backendWithCounts()
    renderWithProviders(<ValuationsListPage />, { route: '/valuations?chip=expired' })
    await waitFor(() => expect(listCalls(backend).at(-1)!.params.get('chip')).toBe('expired'))
    expect(tab('expired')).toHaveAttribute('aria-pressed', 'true')

    await user.click(tab('unattached'))
    await waitFor(() => expect(listCalls(backend).at(-1)!.params.get('chip')).toBe('unattached'))
    await user.click(tab('all'))
    await waitFor(() => expect(listCalls(backend).at(-1)!.params.get('chip')).toBeNull())
  })

  it('an own view saved on a queue opens that queue again', async () => {
    const user = userEvent.setup()
    const backend = backendWithCounts()
    renderWithProviders(<ValuationsListPage />, { route: '/valuations?chip=mine' })
    await screen.findByText('B-000001')

    await user.click(screen.getByRole('button', { name: new RegExp(i18n.t('common.viewsAndFilters.confirmSaveView')) }))
    await user.type(screen.getByPlaceholderText(i18n.t('common.viewsAndFilters.savePlaceholder')), 'Meine offenen{Enter}')
    await user.click(tab('all'))
    await waitFor(() => expect(listCalls(backend).at(-1)!.params.get('chip')).toBeNull())

    await user.click(screen.getByRole('button', { name: /^Meine offenen/ }))
    await waitFor(() => expect(listCalls(backend).at(-1)!.params.get('chip')).toBe('mine'))
    expect(screen.getByRole('button', { name: /^Meine offenen/ })).toHaveAttribute('aria-pressed', 'true')
  })

  it('an own view saved on a tab the list no longer has opens «Alle» and is no tab\'s (ADR-102, ADR-416)', async () => {
    seedSavedView('valuations.list', { id: 'v-1', name: 'Alter Tab', snapshot: { filters: [], scope: 'retired' } })
    const user = userEvent.setup()
    const backend = backendWithCounts()
    renderWithProviders(<ValuationsListPage />, { route: '/valuations?chip=valid' })
    await screen.findByText('B-000001')

    await user.click(screen.getByRole('button', { name: /^Alter Tab/ }))
    await waitFor(() => expect(listCalls(backend).at(-1)!.params.get('chip')).toBeNull())
    expect(screen.getByRole('button', { name: /^Alter Tab/ })).toHaveAttribute('aria-pressed', 'false')
  })
})
