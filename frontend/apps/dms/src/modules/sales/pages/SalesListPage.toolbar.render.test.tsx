// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend, type FakeBackend } from '../../../test/fakeBackend'
import { seedSavedView } from '../../../test/savedViewUrl'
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
          // Alle 9, Meine 6, Offerten 5, Verträge 4, Nicht zugewiesen 2, Fahrzeug geändert 1, Übergaben 3.
          const p = req.params
          const total =
            p.get('ownerUserId') === 'user-1' ? 6
            : p.get('entityType') === 'offer' ? 5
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

const VIEWS = ['all', 'mine', 'offers', 'contracts', 'unassigned', 'vehicleChanged', 'handovers'] as const
const tab = (key: (typeof VIEWS)[number]) =>
  screen.getByRole('button', { name: new RegExp(`^${i18n.t(`salesList.views.${key}`)}(,|$)`) })

describe('SalesListPage — the toolbar line (KAN-1207)', () => {
  it('shows «Meine» and the six queues as tabs with their counts; «Alle» is current', async () => {
    backendWithCounts()
    renderWithProviders(<SalesListPage />, { route: '/sales' })
    await screen.findByText('O-2026-0001')
    const counts = { all: 9, mine: 6, offers: 5, contracts: 4, unassigned: 2, vehicleChanged: 1, handovers: 3 }
    for (const key of VIEWS) {
      await waitFor(() => expect(tab(key).textContent).toContain(String(counts[key])))
    }
    expect(tab('all')).toHaveAttribute('aria-pressed', 'true')
    // The old action bar's column panel is gone: the columns are in «Ansicht».
    expect(screen.queryByRole('button', { name: i18n.t('common.columnPanel.trigger') })).toBeNull()
    expect(screen.getByRole('button', { name: i18n.t('common.gridToolbar.view') })).toBeInTheDocument()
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

  it('«Meine» sends the signed-in user as the responsible seller', async () => {
    const user = userEvent.setup()
    const backend = backendWithCounts()
    renderWithProviders(<SalesListPage />, { route: '/sales' })
    await screen.findByText('O-2026-0001')
    // The tabs in Anto's order: «Meine» right after «Alle».
    expect(tab('all').compareDocumentPosition(tab('mine')) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    expect(tab('mine').compareDocumentPosition(tab('offers')) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()

    await user.click(tab('mine'))
    await waitFor(() => expect(listCalls(backend).at(-1)!.params.get('ownerUserId')).toBe('user-1'))
    expect(tab('mine')).toHaveAttribute('aria-pressed', 'true')
  })

  it.each([
    ['type=offer', 'offers', 'entityType', 'offer'],
    ['type=contract', 'contracts', 'entityType', 'contract'],
    ['owner=unassigned', 'unassigned', 'unassigned', 'true'],
    ['vehicle=changed', 'vehicleChanged', 'vehicleChanged', 'true'],
  ] as const)('a link from before the tabs (%s) still opens its queue', async (query, key, param, value) => {
    const backend = backendWithCounts()
    renderWithProviders(<SalesListPage />, { route: `/sales?${query}` })
    await waitFor(() => expect(listCalls(backend).at(-1)!.params.get(param)).toBe(value))
    expect(tab(key)).toHaveAttribute('aria-pressed', 'true')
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
    const backend = backendWithCounts()
    renderWithProviders(<SalesListPage />, { route: '/sales' })
    await screen.findByText('O-2026-0001')

    const column = i18n.t('salesList.columns.vehicleChanged')
    await user.click(screen.getByRole('button', { name: i18n.t('common.gridFilter.headingOpen', { column }) }))
    const dialog = await screen.findByRole('dialog')
    // The field's own editor: its label is the schema field's, sorting by `vehicleChangedAt`.
    expect(within(dialog).getByText(i18n.t('salesList.columns.vehicleChanged'))).toBeInTheDocument()
    await user.click(within(dialog).getByRole('button', { name: new RegExp(i18n.t('common.filterEditor.sortAscending.date')) }))
    await waitFor(() => expect(listCalls(backend).at(-1)!.params.get('sort')).toMatch(/^vehicleChangedAt:/))
  })
})

describe('SalesListPage — own views keep their queue and the list\'s preferences (KAN-1207)', () => {
  const layout = (hidden: string[]) => ({ order: [], hidden, widths: {}, pinnedLeft: [] })
  const stored = (key: string) => JSON.parse(window.localStorage.getItem(`dms.preferences.grid.${key}`) ?? 'null')

  it('an own view applied on «Übergaben» opens the list with its layout and sort; «Übergaben» keeps its own', async () => {
    window.localStorage.clear()
    seedSavedView('sales.deals.list', {
      id: 'v-1', name: 'Nach Nummer', snapshot: { sort: [{ field: 'number', direction: 'asc' }], columnLayout: layout(['contactLabel']), filters: [] },
    })
    const user = userEvent.setup()
    const backend = backendWithCounts()
    renderWithProviders(<SalesListPage />, { route: '/sales?view=handovers' })
    await screen.findByText('O-2026-0001')
    const handoversBefore = stored('sales.deals.handovers')

    await user.click(screen.getByRole('button', { name: /^Nach Nummer/ }))
    await waitFor(() => {
      const last = listCalls(backend).at(-1)!.params
      expect(last.get('handovers')).toBeNull()
      expect(last.get('sort')).toBe('number:asc')
    })
    await waitFor(() => expect(screen.queryByRole('columnheader', { name: new RegExp(i18n.t('salesList.columns.contact')) })).toBeNull())
    expect(stored('sales.deals.list')?.sort).toEqual([{ field: 'number', direction: 'asc' }])
    expect(stored('sales.deals.handovers')).toEqual(handoversBefore)
  })

  it('an own view saved on a queue holds the queue: opened again, it shows that queue\'s rows', async () => {
    window.localStorage.clear()
    const user = userEvent.setup()
    const backend = backendWithCounts()
    renderWithProviders(<SalesListPage />, { route: '/sales?view=offers' })
    await screen.findByText('O-2026-0001')

    await user.click(screen.getByRole('button', { name: new RegExp(i18n.t('common.viewsAndFilters.confirmSaveView')) }))
    await user.type(screen.getByPlaceholderText(i18n.t('common.viewsAndFilters.savePlaceholder')), 'Nur Offerten{Enter}')
    await user.click(tab('all'))
    await waitFor(() => expect(listCalls(backend).at(-1)!.params.get('entityType')).toBeNull())

    await user.click(screen.getByRole('button', { name: /^Nur Offerten/ }))
    await waitFor(() => expect(listCalls(backend).at(-1)!.params.get('entityType')).toBe('offer'))
    expect(screen.getByRole('button', { name: /^Nur Offerten/ })).toHaveAttribute('aria-pressed', 'true')
  })

  it('an own view saved on «Übergaben» opens it again and writes «Übergaben»\'s preferences, never the list\'s', async () => {
    window.localStorage.clear()
    seedSavedView('sales.deals.list', {
      id: 'v-2', name: 'Übergaben nach Nummer',
      snapshot: { sort: [{ field: 'number', direction: 'asc' }], columnLayout: layout(['contactLabel']), filters: [], scope: 'handovers' },
    })
    const user = userEvent.setup()
    const backend = backendWithCounts()
    renderWithProviders(<SalesListPage />, { route: '/sales' })
    await screen.findByText('O-2026-0001')
    const listBefore = stored('sales.deals.list')

    await user.click(screen.getByRole('button', { name: /^Übergaben nach Nummer/ }))
    await waitFor(() => {
      const last = listCalls(backend).at(-1)!.params
      expect(last.get('handovers')).toBe('true')
      expect(last.get('sort')).toBe('number:asc')
    })
    expect(stored('sales.deals.handovers')?.sort).toEqual([{ field: 'number', direction: 'asc' }])
    expect(stored('sales.deals.list')).toEqual(listBefore)
    expect(screen.getByRole('button', { name: /^Übergaben nach Nummer/ })).toHaveAttribute('aria-pressed', 'true')
  })

  it('an own view saved on a tab the list no longer has opens «Alle» and is no tab\'s (ADR-102, ADR-416)', async () => {
    window.localStorage.clear()
    seedSavedView('sales.deals.list', { id: 'v-3', name: 'Alter Tab', snapshot: { filters: [], scope: 'retired' } })
    const user = userEvent.setup()
    const backend = backendWithCounts()
    renderWithProviders(<SalesListPage />, { route: '/sales?view=offers' })
    await screen.findByText('O-2026-0001')

    await user.click(screen.getByRole('button', { name: /^Alter Tab/ }))
    await waitFor(() => expect(listCalls(backend).at(-1)!.params.get('entityType')).toBeNull())
    expect(screen.getByRole('button', { name: /^Alter Tab/ })).toHaveAttribute('aria-pressed', 'false')
    expect(tab('all')).toHaveAttribute('aria-pressed', 'false')
  })
})
