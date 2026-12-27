// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { FilterPredicate } from '@nexotec/ui-kit'
import i18n from '../../../i18n'
import { contact } from '../../../test/fixtures'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend, status, type FakeBackend } from '../../../test/fakeBackend'
import { ServiceOrdersListPage } from './ServiceOrdersListPage'
import { summary } from '../test/serviceOrderFixtures'

// KAN-1668, criterion 9: a contact's number opens the list with that contact's orders; the narrowing is
// one filter where the grid shows its filters, removed by its ✕, and lives in the address.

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

const listCalls = (backend: FakeBackend) => backend.callsTo(/^\/service-orders$/, 'GET').filter((c) => c.params.get('limit') !== '1')
const lastNarrowing = (backend: FakeBackend) => {
  const { params } = listCalls(backend).at(-1)!
  return [params.get('contactId'), params.get('contactOrders')]
}

function open(route: string, readContact: () => unknown = () => contact({ id: 'c1', firstName: 'Thomas', lastName: 'Meier' })) {
  const backend = installFakeBackend([
    { method: 'GET', match: /^\/contacts\/c1$/, handler: readContact },
    { method: 'GET', match: /^\/service-orders$/, handler: () => ({ items: [summary()], nextCursor: null, total: 1, totalIsEstimate: false }) },
  ])
  renderWithProviders(<ServiceOrdersListPage />, { route })
  return backend
}
const chips = () => document.querySelector<HTMLElement>('[data-grid-filter-chips]')
const removeChip = () => screen.getByRole('button', { name: i18n.t('common.gridToolbar.removeFilter', { field: 'Kontakt' }) })

afterEach(() => window.localStorage.clear())

describe('the order list narrowed to a contact (KAN-1668)', () => {
  it.each([
    ['open', 'Kontakt: Thomas Meier · offen'],
    ['done', 'Kontakt: Thomas Meier · erledigt'],
  ])('%s: asks for exactly these orders and says so in one filter', async (orders, label) => {
    const backend = open(`/aftersales?contactId=c1&contactOrders=${orders}`)
    expect(await screen.findByText(label)).toBeTruthy()
    expect(listCalls(backend).map((c) => [c.params.get('contactId'), c.params.get('contactOrders')])).toEqual([['c1', orders]])
    // Its text opens no editor: the grid has no field behind it.
    expect(screen.queryByRole('button', { name: label })).toBeNull()
  })

  it('its ✕ gives the whole list back', async () => {
    const user = userEvent.setup()
    const backend = open('/aftersales?contactId=c1&contactOrders=open')
    await screen.findByText('Kontakt: Thomas Meier · offen')
    await user.click(removeChip())
    await waitFor(() => expect(lastNarrowing(backend)).toEqual([null, null]))
    expect(chips()).toBeNull()
  })

  it('stands beside a grid filter; «Alle entfernen» removes both', async () => {
    const user = userEvent.setup()
    const filter: FilterPredicate = { id: 'p', fieldId: 'state', type: 'select', condition: 'is', value: 'accepted' }
    const backend = open(`/aftersales?contactId=c1&contactOrders=open&filters=${encodeURIComponent(JSON.stringify([filter]))}`)
    await screen.findByText('Kontakt: Thomas Meier · offen')
    await waitFor(() => expect(listCalls(backend).at(-1)!.params.getAll('filter')).toEqual(['state:is:accepted']))
    expect(lastNarrowing(backend)).toEqual(['c1', 'open'])
    await user.click(within(chips()!).getByRole('button', { name: i18n.t('common.gridToolbar.clearAllFilters') }))
    await waitFor(() => expect(lastNarrowing(backend)).toEqual([null, null]))
    expect(listCalls(backend).at(-1)!.params.getAll('filter')).toEqual([])
    expect(chips()).toBeNull()
  })

  it('a contact alone lists every order of theirs; an unknown word is not sent', async () => {
    const backend = open('/aftersales?contactId=c1&contactOrders=nonsense')
    expect(await screen.findByText('Kontakt: Thomas Meier')).toBeTruthy()
    expect(lastNarrowing(backend)).toEqual(['c1', null])
  })

  it('a contact whose name cannot be read still leaves a filter to remove', async () => {
    const user = userEvent.setup()
    const backend = open('/aftersales?contactId=c1&contactOrders=done', () => status(404, { error: { code: 'not_found', message: 'x' } }))
    expect(await screen.findByText('Kontakt · erledigt')).toBeTruthy()
    await user.click(removeChip())
    await waitFor(() => expect(lastNarrowing(backend)).toEqual([null, null]))
  })

  it('without a contact in the address nothing is narrowed and no contact is read', async () => {
    const backend = open('/aftersales?contactOrders=open')
    await screen.findByText('WA-2026-0406')
    expect(lastNarrowing(backend)).toEqual([null, null])
    expect(chips()).toBeNull()
    expect(backend.callsTo(/^\/contacts\/c1$/, 'GET')).toEqual([])
  })
})
