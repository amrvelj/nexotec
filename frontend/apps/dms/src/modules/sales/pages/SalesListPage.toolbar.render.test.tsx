// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend, type FakeBackend } from '../../../test/fakeBackend'
import { SalesListPage } from './SalesListPage'

// KAN-1207 (UIR-04, ADR-377): the Sales list on the toolbar line — the queues it had as chips are
// tabs with their counts, one current at a time; each field filters from its heading.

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

const deal = {
  id: 'd-1', tenantId: 'dealership-1', entityType: 'offer', number: 'O-2026-0001', status: 'open',
  offerId: 'o-1', offerNumber: 'O-2026-0001', contractId: null, contractNumber: null,
  contactId: 'k-1', contactLabel: 'Ursula Vogt', contactLocality: 'Bern', vehicleLabel: 'VW Golf',
  ownerUserId: 'u-1', ownerLabel: 'Sara Seller', grossPrice: '25000.00', margin: null, documentsCount: 0,
  vehicleChangedAt: null, version: 1, createdAt: '2026-10-01T10:00:00Z', updatedAt: '2026-10-02T10:00:00Z',
}

const listCalls = (backend: FakeBackend) => backend.callsTo(/^\/sales\/deals$/, 'GET').filter((c) => c.params.get('limit') === '50')

function backendWithCounts() {
  return installFakeBackend([
    {
      match: /^\/sales\/deals$/,
      handler: (req) => {
        if (req.params.get('limit') === '1') {
          // Alle 9, Offerten 5, Verträge 4, Nicht zugewiesen 2, Fahrzeug geändert 1, Übergaben 3.
          const p = req.params
          const total =
            p.get('entityType') === 'offer' ? 5
            : p.get('entityType') === 'contract' ? 4
            : p.get('unassigned') === 'true' ? 2
            : p.get('vehicleChanged') === 'true' ? 1
            : p.get('handovers') === 'true' ? 3
            : 9
          return { items: [], nextCursor: null, total, totalIsEstimate: false }
        }
        return { items: [deal], nextCursor: null, total: 1, totalIsEstimate: false }
      },
    },
  ])
}

const VIEWS = ['all', 'offers', 'contracts', 'unassigned', 'vehicleChanged', 'handovers'] as const
const tab = (key: (typeof VIEWS)[number]) =>
  screen.getByRole('button', { name: new RegExp(`^${i18n.t(`salesList.views.${key}`)}(,|$)`) })

describe('SalesListPage — the toolbar line (KAN-1207)', () => {
  it('shows the six queues as tabs with their counts; «Alle» is current', async () => {
    backendWithCounts()
    renderWithProviders(<SalesListPage />, { route: '/sales' })
    await screen.findByText('O-2026-0001')
    const counts = { all: 9, offers: 5, contracts: 4, unassigned: 2, vehicleChanged: 1, handovers: 3 }
    for (const key of VIEWS) {
      await waitFor(() => expect(tab(key).textContent).toContain(String(counts[key])))
    }
    expect(tab('all')).toHaveAttribute('aria-pressed', 'true')
    // The old chips are gone: one line, no second row of buttons.
    expect(screen.queryByRole('button', { name: i18n.t('common.columnPanel.trigger') })).toBeNull()
  })

  it('a tab sends its queue, lives in the URL and is the current one; «Alle» sends none', async () => {
    const user = userEvent.setup()
    const backend = backendWithCounts()
    renderWithProviders(<SalesListPage />, { route: '/sales' })
    await screen.findByText('O-2026-0001')

    await user.click(tab('contracts'))
    await waitFor(() => expect(listCalls(backend).at(-1)!.params.get('entityType')).toBe('contract'))
    expect(tab('contracts')).toHaveAttribute('aria-pressed', 'true')
    expect(tab('all')).toHaveAttribute('aria-pressed', 'false')

    await user.click(tab('all'))
    await waitFor(() => expect(listCalls(backend).at(-1)!.params.get('entityType')).toBeNull())
  })

  it('a link from before the tabs still opens its queue', async () => {
    const backend = backendWithCounts()
    renderWithProviders(<SalesListPage />, { route: '/sales?type=offer' })
    await waitFor(() => expect(listCalls(backend).at(-1)!.params.get('entityType')).toBe('offer'))
    expect(tab('offers')).toHaveAttribute('aria-pressed', 'true')
  })

  it('«Art»’s heading opens the one filter editor; a tick is sent and counted on «Filter»', async () => {
    const user = userEvent.setup()
    const backend = backendWithCounts()
    renderWithProviders(<SalesListPage />, { route: '/sales' })
    await screen.findByText('O-2026-0001')

    const column = i18n.t('salesList.columns.type')
    await user.click(screen.getByRole('button', { name: i18n.t('common.gridFilter.headingOpen', { column }) }))
    const dialog = await screen.findByRole('dialog')
    await user.click(within(dialog).getByLabelText(i18n.t('salesEnums.entityType.contract')))

    await waitFor(() => expect(listCalls(backend).at(-1)!.params.getAll('filter')).toEqual(['entityType:in:contract']))
    expect(await screen.findByRole('button', { name: i18n.t('common.gridToolbar.filterWithCount', { count: 1 }) })).toBeInTheDocument()
  })

  it('«Fahrzeug geändert»’s heading opens the filter of its own field, `vehicleChangedAt`', async () => {
    const user = userEvent.setup()
    backendWithCounts()
    renderWithProviders(<SalesListPage />, { route: '/sales' })
    await screen.findByText('O-2026-0001')

    const column = i18n.t('salesList.columns.vehicleChanged')
    await user.click(screen.getByRole('button', { name: i18n.t('common.gridFilter.headingOpen', { column }) }))
    expect(await screen.findByRole('dialog')).toBeInTheDocument()
  })
})
