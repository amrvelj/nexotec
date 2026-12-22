// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest'
import { screen, waitFor } from '@testing-library/react'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend } from '../../../test/fakeBackend'
import type { StockItemPage } from '../../../api/types'
import { StockListPage } from './StockListPage'

// KAN-458: «Zustand = Neu» was offered, shown as one active filter, and never
// sent — the grid still listed used cars. The grid now sends it, and a
// predicate it does not offer (a hand-edited link, an old saved view) is
// neither sent nor counted as active.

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

const EMPTY_PAGE: StockItemPage = { items: [], nextCursor: null, total: 0, totalIsEstimate: false }

function routeWith(predicates: object[]): string {
  return `/stock?filters=${encodeURIComponent(JSON.stringify(predicates))}`
}

/** KAN-1205: the toolbar's «Filter», named with the count of filters set. */
async function filterCount(count: number): Promise<HTMLElement> {
  return screen.findByRole('button', { name: count > 0 ? i18n.t('common.gridToolbar.filterWithCount', { count }) : i18n.t('common.gridToolbar.filter') })
}

/** The list's own read — not a tab's count (`limit=1`, KAN-1205). */
function listCalls(backend: ReturnType<typeof installFakeBackend>) {
  return backend.callsTo(/^\/inventory\/stock-items$/, 'GET').filter((call) => call.params.get('limit') !== '1')
}

describe('StockListPage — every filter it shows is sent (KAN-458)', () => {
  it('offers every column of the served schema as a filter, with «zwischen» on a price (KAN-461)', async () => {
    const backend = installFakeBackend([{ match: /^\/inventory\/stock-items$/, handler: () => EMPTY_PAGE }])
    renderWithProviders(<StockListPage />, {
      route: routeWith([{ id: 'p1', fieldId: 'listPrice', type: 'number', condition: 'between', value: 10000, valueTo: 20000 }]),
    })

    await waitFor(() => expect(listCalls(backend).length).toBeGreaterThan(0))
    const call = listCalls(backend).at(-1)!
    expect(call.params.getAll('filter')).toEqual(['listPrice:between:10000.00,20000.00'])
  })


  it('«Zustand = Neu» in the URL is sent as condition=new and counted as one active filter', async () => {
    const backend = installFakeBackend([{ match: /^\/inventory\/stock-items$/, handler: () => EMPTY_PAGE }])

    renderWithProviders(<StockListPage />, {
      route: routeWith([{ id: 'p1', fieldId: 'condition', type: 'select', condition: 'is', value: 'new' }]),
    })

    await waitFor(() => expect(listCalls(backend).length).toBeGreaterThan(0))
    const call = listCalls(backend).at(-1)!
    // KAN-461: one `filter` parameter per predicate, field:condition:value.
    expect(call.params.getAll('filter')).toEqual(['condition:is:new'])
    expect(await filterCount(1)).toBeInTheDocument()
  })

  it('combines with the lifecycle filter', async () => {
    const backend = installFakeBackend([{ match: /^\/inventory\/stock-items$/, handler: () => EMPTY_PAGE }])

    renderWithProviders(<StockListPage />, {
      route: routeWith([
        { id: 'p1', fieldId: 'condition', type: 'select', condition: 'is', value: 'used' },
        { id: 'p2', fieldId: 'lifecycleStatus', type: 'select', condition: 'is', value: 'in_stock' },
      ]),
    })

    await waitFor(() => expect(listCalls(backend).length).toBeGreaterThan(0))
    const call = listCalls(backend).at(-1)!
    expect(call.params.getAll('filter')).toEqual(['condition:is:used', 'lifecycleStatus:is:in_stock'])
  })

  it('a predicate the grid does not offer — an unknown field — is neither sent nor shown as active', async () => {
    const backend = installFakeBackend([{ match: /^\/inventory\/stock-items$/, handler: () => EMPTY_PAGE }])

    renderWithProviders(<StockListPage />, {
      route: routeWith([{ id: 'p2', fieldId: 'fuelType', type: 'select', condition: 'is', value: 'petrol' }]),
    })

    await waitFor(() => expect(listCalls(backend).length).toBeGreaterThan(0))
    const call = listCalls(backend).at(-1)!
    expect(call.params.get('fuelType')).toBeNull()
    expect(call.params.getAll('filter')).toEqual([])
    expect(await filterCount(0)).toBeInTheDocument()
  })

  it('Zustand «ist nicht Occasion» is sent as condition:isNot and shown as active (KAN-476)', async () => {
    const backend = installFakeBackend([{ match: /^\/inventory\/stock-items$/, handler: () => EMPTY_PAGE }])

    renderWithProviders(<StockListPage />, {
      route: routeWith([{ id: 'p1', fieldId: 'condition', type: 'select', condition: 'isNot', value: 'used' }]),
    })

    await waitFor(() => expect(listCalls(backend).length).toBeGreaterThan(0))
    const call = listCalls(backend).at(-1)!
    expect(call.params.getAll('filter')).toEqual(['condition:isNot:used'])
    expect(call.params.get('condition_not')).toBeNull()
    expect(await filterCount(1)).toBeInTheDocument()
  })
})
