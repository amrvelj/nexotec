// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend, type FakeBackend } from '../../../test/fakeBackend'
import { seedSavedView } from '../../../test/savedViewUrl'
import { ServiceOrdersListPage } from './ServiceOrdersListPage'
import { summary } from '../test/serviceOrderFixtures'

// KAN-1207 (UIR-04, ADR-377): the workshop orders on the toolbar line — «Alle» and the six chips
// (KAN-812, KAN-866, KAN-1248) are tabs with their counts, one current at a time, in the URL as before
// (`chip=…`); own views remember their tab (ADR-416), and one the grid narrowed is no tab's (ADR-102).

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

const VIEWS = ['all', 'arriving_today', 'pick_up_today', 'in_workshop', 'waiting_for_answer', 'ready_for_billing', 'unassigned'] as const
const COUNTS: Record<string, number> = {
  all: 20, arriving_today: 3, pick_up_today: 2, in_workshop: 7, waiting_for_answer: 1, ready_for_billing: 4, unassigned: 5,
}

const listCalls = (backend: FakeBackend) => backend.callsTo(/^\/service-orders$/, 'GET').filter((c) => c.params.get('limit') !== '1')

function backendWithCounts() {
  return installFakeBackend([
    {
      method: 'GET',
      match: /^\/service-orders$/,
      handler: (req) =>
        req.params.get('limit') === '1'
          ? { items: [], nextCursor: null, total: COUNTS[req.params.get('chip') ?? 'all'], totalIsEstimate: false }
          : { items: [summary()], nextCursor: null, total: 1, totalIsEstimate: false },
    },
  ])
}

const escape = (text: string) => text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
const tab = (key: string) => screen.getByRole('button', { name: new RegExp(`^${escape(i18n.t(`serviceOrders.views.${key}`))}(,|$)`) })

afterEach(() => window.localStorage.clear())

describe('ServiceOrdersListPage — the toolbar line (KAN-1207)', () => {
  it('shows «Alle» and the six queues as tabs with their counts; the old panels are gone', async () => {
    backendWithCounts()
    renderWithProviders(<ServiceOrdersListPage />, { route: '/aftersales' })
    await screen.findByText('WA-2026-0406')
    for (const key of VIEWS) {
      await waitFor(() => expect(tab(key).textContent).toContain(String(COUNTS[key])))
    }
    expect(tab('all')).toHaveAttribute('aria-pressed', 'true')
    expect(screen.queryByTestId('order-chips')).toBeNull()
    expect(screen.queryByRole('button', { name: i18n.t('common.columnPanel.trigger') })).toBeNull()
  })

  it('a tab sends its queue and is the current one; «Alle» sends none', async () => {
    const user = userEvent.setup()
    const backend = backendWithCounts()
    renderWithProviders(<ServiceOrdersListPage />, { route: '/aftersales?chip=ready_for_billing' })
    await waitFor(() => expect(listCalls(backend).at(-1)!.params.get('chip')).toBe('ready_for_billing'))
    expect(tab('ready_for_billing')).toHaveAttribute('aria-pressed', 'true')

    await user.click(tab('all'))
    await waitFor(() => expect(listCalls(backend).at(-1)!.params.get('chip')).toBeNull())
  })

  it('an unknown chip in the URL opens «Alle» and sends none', async () => {
    const backend = backendWithCounts()
    renderWithProviders(<ServiceOrdersListPage />, { route: '/aftersales?chip=nonsense' })
    await waitFor(() => expect(listCalls(backend).length).toBeGreaterThan(0))
    expect(listCalls(backend).at(-1)!.params.get('chip')).toBeNull()
    expect(tab('all')).toHaveAttribute('aria-pressed', 'true')
  })

  it('an own view saved on a queue opens that queue again', async () => {
    const user = userEvent.setup()
    const backend = backendWithCounts()
    renderWithProviders(<ServiceOrdersListPage />, { route: '/aftersales?chip=in_workshop' })
    await screen.findByText('WA-2026-0406')

    await user.click(screen.getByRole('button', { name: new RegExp(i18n.t('common.viewsAndFilters.confirmSaveView')) }))
    await user.type(screen.getByPlaceholderText(i18n.t('common.viewsAndFilters.savePlaceholder')), 'Im Haus{Enter}')
    await user.click(tab('all'))
    await waitFor(() => expect(listCalls(backend).at(-1)!.params.get('chip')).toBeNull())

    await user.click(screen.getByRole('button', { name: /^Im Haus/ }))
    await waitFor(() => expect(listCalls(backend).at(-1)!.params.get('chip')).toBe('in_workshop'))
    expect(screen.getByRole('button', { name: /^Im Haus/ })).toHaveAttribute('aria-pressed', 'true')
  })

  it('an own view saved before the tabs (no scope) opens «Alle» and is the current one', async () => {
    seedSavedView('serviceOrders.list', { id: 'v-1', name: 'Nach Nummer', snapshot: { sort: [{ field: 'orderNumber', direction: 'asc' }], filters: [] } })
    const user = userEvent.setup()
    const backend = backendWithCounts()
    renderWithProviders(<ServiceOrdersListPage />, { route: '/aftersales?chip=unassigned' })
    await screen.findByText('WA-2026-0406')

    await user.click(screen.getByRole('button', { name: /^Nach Nummer/ }))
    await waitFor(() => {
      const last = listCalls(backend).at(-1)!.params
      expect(last.get('chip')).toBeNull()
      expect(last.get('sort')).toBe('orderNumber:asc')
    })
    expect(screen.getByRole('button', { name: /^Nach Nummer/ })).toHaveAttribute('aria-pressed', 'true')
  })

  it('an own view whose filter the grid does not offer is no tab\'s (ADR-102), and the filter is not sent', async () => {
    seedSavedView('serviceOrders.list', {
      id: 'v-2', name: 'Alt', snapshot: { filters: [{ id: 'p', fieldId: 'kontrollschild', type: 'text', condition: 'equals', value: 'ZH 1' }] },
    })
    const user = userEvent.setup()
    const backend = backendWithCounts()
    renderWithProviders(<ServiceOrdersListPage />, { route: '/aftersales' })
    await screen.findByText('WA-2026-0406')

    await user.click(screen.getByRole('button', { name: /^Alt/ }))
    await waitFor(() => expect(screen.getByRole('button', { name: /^Alt/ })).toHaveAttribute('aria-pressed', 'false'))
    expect(listCalls(backend).every((c) => c.params.getAll('filter').length === 0)).toBe(true)
  })

  it('an own view saved on a tab the list no longer has opens «Alle» and is no tab\'s (ADR-416)', async () => {
    seedSavedView('serviceOrders.list', { id: 'v-3', name: 'Alter Tab', snapshot: { filters: [], scope: 'retired' } })
    const user = userEvent.setup()
    const backend = backendWithCounts()
    renderWithProviders(<ServiceOrdersListPage />, { route: '/aftersales?chip=in_workshop' })
    await screen.findByText('WA-2026-0406')

    await user.click(screen.getByRole('button', { name: /^Alter Tab/ }))
    await waitFor(() => expect(listCalls(backend).at(-1)!.params.get('chip')).toBeNull())
    expect(screen.getByRole('button', { name: /^Alter Tab/ })).toHaveAttribute('aria-pressed', 'false')
  })

  it('the filtered empty state clears the search, the filters, the tab and the applied view', async () => {
    const user = userEvent.setup()
    installFakeBackend([
      {
        method: 'GET',
        match: /^\/service-orders$/,
        handler: (req) => ({ items: req.params.get('chip') ? [] : [summary()], nextCursor: null, total: 0, totalIsEstimate: false }),
      },
    ])
    renderWithProviders(<ServiceOrdersListPage />, { route: '/aftersales?chip=waiting_for_answer' })
    await user.click(await screen.findByRole('button', { name: i18n.t('serviceOrders.emptyFilteredState.action') }))
    expect(await screen.findByText('WA-2026-0406')).toBeInTheDocument()
    expect(tab('all')).toHaveAttribute('aria-pressed', 'true')
  })
})
