// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest'
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend } from '../../../test/fakeBackend'
import type { GroupStockDealershipList, StockItemGroupPage, StockItemPage } from '../../../api/types'
import { StockListPage } from './StockListPage'

// KAN-565 — ADR-055 says group stock is «a scope switch with the dealership
// as a filter», and the group grid had no filter at all: «which of the
// sister Betrieb's cars matches this contact» could not be narrowed to one
// Betrieb. It now offers «Betrieb ist / ist nicht», its options the group's
// roster, its predicate in the URL beside ?scope=group.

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

const EMPTY_GROUP_PAGE: StockItemGroupPage = { items: [], nextCursor: null, total: 0, totalIsEstimate: false }
const EMPTY_OWN_PAGE: StockItemPage = { items: [], nextCursor: null, total: 0, totalIsEstimate: false }
const ROSTER: GroupStockDealershipList = {
  items: [
    { id: 'd-1', label: 'Garage Nord AG' },
    { id: 'd-2', label: 'Garage Süd AG' },
  ],
}

function backend() {
  return installFakeBackend([
    { match: /^\/inventory\/groups\/mine\/dealerships$/, handler: () => ROSTER },
    { match: /^\/inventory\/groups\/mine\/stock-items$/, handler: () => EMPTY_GROUP_PAGE },
    { match: /^\/inventory\/stock-items$/, handler: () => EMPTY_OWN_PAGE },
  ])
}

function groupRouteWith(predicates: object[]): string {
  return `/stock?scope=group&filters=${encodeURIComponent(JSON.stringify(predicates))}`
}

/** KAN-1205: the toolbar line's «Filter», named with the count of filters set. */
async function filterButton(count = 0): Promise<HTMLElement> {
  return screen.findByRole('button', { name: count > 0 ? i18n.t('common.gridToolbar.filterWithCount', { count }) : i18n.t('common.gridToolbar.filter') })
}

const lastListingCall = (fake: ReturnType<typeof backend>) =>
  fake.callsTo(/^\/inventory\/groups\/mine\/stock-items$/, 'GET').at(-1)!

describe('StockListPage — group stock filtered by Betrieb (KAN-565)', () => {
  it('«Betrieb ist Garage Süd AG» in the URL is sent as dealershipId and counted as one active filter', async () => {
    const fake = backend()
    renderWithProviders(<StockListPage />, {
      route: groupRouteWith([{ id: 'p1', fieldId: 'dealershipId', type: 'select', condition: 'is', value: 'd-2' }]),
    })

    await waitFor(() => expect(lastListingCall(fake)?.params.getAll('dealershipId')).toEqual(['d-2']))
    expect(lastListingCall(fake).params.get('dealershipIdNot')).toBeNull()
    expect(await filterButton(1)).toBeInTheDocument()
    // The options are the group's roster, read from its own endpoint.
    expect(fake.callsTo(/^\/inventory\/groups\/mine\/dealerships$/, 'GET').length).toBeGreaterThan(0)
  })

  it('«ist nicht» is sent as dealershipIdNot', async () => {
    const fake = backend()
    renderWithProviders(<StockListPage />, {
      route: groupRouteWith([{ id: 'p1', fieldId: 'dealershipId', type: 'select', condition: 'isNot', value: 'd-1' }]),
    })

    await waitFor(() => expect(lastListingCall(fake)?.params.getAll('dealershipIdNot')).toEqual(['d-1']))
    expect(lastListingCall(fake).params.get('dealershipId')).toBeNull()
  })

  it('an own-stock predicate in a group URL is neither sent nor shown (ADR-102)', async () => {
    const fake = backend()
    renderWithProviders(<StockListPage />, {
      route: groupRouteWith([{ id: 'p1', fieldId: 'condition', type: 'select', condition: 'is', value: 'new' }]),
    })

    await waitFor(() => expect(lastListingCall(fake)).toBeDefined())
    const sent = lastListingCall(fake).params
    for (const name of ['condition', 'dealershipId', 'dealershipIdNot']) expect(sent.get(name)).toBeNull()
    expect(await filterButton(0)).toBeInTheDocument()
  })

  it('a Betrieb picked in the filter editor is sent and shown as a chip (KAN-1205: the toolbar line)', async () => {
    const user = userEvent.setup()
    const fake = backend()
    renderWithProviders(<StockListPage />, { route: '/stock?scope=group' })

    await waitFor(() => expect(fake.callsTo(/^\/inventory\/groups\/mine\/dealerships$/, 'GET').length).toBeGreaterThan(0))
    await user.click(await filterButton())
    // The one field is the Betrieb.
    await user.click(await screen.findByRole('button', { name: new RegExp(`^${i18n.t('stockList.columns.dealership')}`) }))
    await user.click(await screen.findByRole('checkbox', { name: /Garage Süd AG/ }))

    await waitFor(() => expect(lastListingCall(fake).params.getAll('dealershipId')).toEqual(['d-2']))
    expect(await screen.findByRole('button', { name: i18n.t('common.gridToolbar.removeFilter', { field: i18n.t('stockList.columns.dealership') }) })).toBeInTheDocument()
  })
})

describe('StockListPage — the group grid sorts only on its own fields (KAN-461 review)', () => {
  it('a sort the group cannot apply — the own grid\'s price — is narrowed away, not sent', async () => {
    const fake = backend()
    renderWithProviders(<StockListPage />, { route: '/stock?scope=group&sort=listPrice:asc' })

    await waitFor(() => expect(lastListingCall(fake)).toBeDefined())
    expect(lastListingCall(fake).params.get('sort')).toBe('updatedAt:desc')
  })

  it('a sort it applies is sent as it is', async () => {
    const fake = backend()
    renderWithProviders(<StockListPage />, { route: '/stock?scope=group&sort=stockNumber:asc' })

    await waitFor(() => expect(lastListingCall(fake)).toBeDefined())
    expect(lastListingCall(fake).params.get('sort')).toBe('stockNumber:asc')
  })
})
