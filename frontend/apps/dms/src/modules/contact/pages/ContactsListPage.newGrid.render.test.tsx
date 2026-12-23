// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend, type FakeBackend } from '../../../test/fakeBackend'
import { contact, contactPage } from '../../../test/fixtures'
import { ContactsListPage } from './ContactsListPage'

// KAN-1206 (UIR-03; Anto, 22.12.2026, answers 1 and 2 «A»): the contact list on the new grid — the
// views «Alle», «Meine», «Kunden», «Interessenten», «Gesperrt» as tabs with their counts, and the
// columns «Sperre» (both blocks in one) and «Telefon» (mobile, else landline, else work; ★ preferred).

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

/** The list's own reads, apart from a tab's count (`limit=1`). */
const listCalls = (backend: FakeBackend) =>
  backend.callsTo(/^\/contacts$/, 'GET').filter((call) => call.params.get('limit') !== '1')
const countCalls = (backend: FakeBackend) =>
  backend.callsTo(/^\/contacts$/, 'GET').filter((call) => call.params.get('limit') === '1')

const ROWS = [
  contact({ id: 'c1', contactNumber: 'K-1001', phoneMobile: '+41 79 111 22 33', preferredChannel: 'phone', blocked: true, blockedReason: 'Rechnung offen' }),
  contact({ id: 'c2', contactNumber: 'K-1002', phoneMobile: null, phoneLandline: '+41 31 222 33 44', creditBlock: true }),
  contact({ id: 'c3', contactNumber: 'K-1003', phoneMobile: null, phoneLandline: null, phoneWork: null, blocked: true, creditBlock: true }),
]

function backendWithCounts() {
  return installFakeBackend([
    {
      match: /^\/contacts$/,
      handler: (req) => {
        if (req.params.get('limit') === '1') {
          // Each tab's count: Alle 3, Meine 1, Kunden 2, Interessenten 0, Gesperrt 3.
          const filter = req.params.get('filter')
          const total =
            req.params.get('advisorUserId') === 'user-1' ? 1
            : filter === 'roles:is:customer' ? 2
            : filter === 'lifecycleStatus:is:prospect' ? 0
            : filter === 'blocks:is:true' ? 3
            : 3
          return { items: [], nextCursor: null, total, totalIsEstimate: false }
        }
        return contactPage(ROWS)
      },
    },
  ])
}

const tab = (name: string) => screen.getByRole('button', { name: new RegExp(`^${name}(,|$)`) })
const rowOf = (number: string) => screen.getByText(number).closest('[role="row"]') as HTMLElement

describe('ContactsListPage on the new grid (KAN-1206)', () => {
  it('shows the five views as tabs with their counts; «Meine» is the signed-in user as Betreuer', async () => {
    const backend = backendWithCounts()
    renderWithProviders(<ContactsListPage />, { route: '/contacts' })
    await screen.findByText('K-1001')

    await waitFor(() => expect(countCalls(backend)).toHaveLength(5))
    expect(countCalls(backend).map((call) => call.params.get('advisorUserId') ?? call.params.get('filter'))).toEqual([
      null, 'user-1', 'roles:is:customer', 'lifecycleStatus:is:prospect', 'blocks:is:true',
    ])
    for (const [key, count] of [['all', 3], ['mine', 1], ['customerRole', 2], ['prospects', 0], ['blocked', 3]] as const) {
      await waitFor(() => expect(tab(i18n.t(`contactsList.views.${key}`)).textContent).toContain(String(count)))
    }
    expect(tab(i18n.t('contactsList.views.all'))).toHaveAttribute('aria-pressed', 'true')
  })

  it('a tab applies its filter and is the current one', async () => {
    const backend = backendWithCounts()
    renderWithProviders(<ContactsListPage />, { route: '/contacts' })
    await screen.findByText('K-1001')

    await userEvent.click(tab(i18n.t('contactsList.views.blocked')))
    await waitFor(() => expect(listCalls(backend).at(-1)!.params.getAll('filter')).toEqual(['blocks:is:true']))
    expect(tab(i18n.t('contactsList.views.blocked'))).toHaveAttribute('aria-pressed', 'true')

    await userEvent.click(tab(i18n.t('contactsList.views.mine')))
    await waitFor(() => expect(listCalls(backend).at(-1)!.params.get('advisorUserId')).toBe('user-1'))
    expect(listCalls(backend).at(-1)!.params.getAll('filter')).toEqual([])
  })

  it('«Sperre» says each block in words, its reason on hover; none is a dash', async () => {
    backendWithCounts()
    renderWithProviders(<ContactsListPage />, { route: '/contacts' })
    await screen.findByText('K-1001')

    const blocked = i18n.t('contactsList.columns.blocked')
    const credit = i18n.t('contactsList.columns.creditBlock')
    expect(within(rowOf('K-1001')).getByText(blocked)).toHaveAttribute('title', 'Rechnung offen')
    expect(within(rowOf('K-1002')).getByText(credit)).toBeInTheDocument()
    expect(within(rowOf('K-1003')).getByText(`${blocked}, ${credit}`)).toBeInTheDocument()
  })

  it('«Telefon» is the mobile, else the landline; a ★ when the contact prefers the phone', async () => {
    backendWithCounts()
    renderWithProviders(<ContactsListPage />, { route: '/contacts' })
    await screen.findByText('K-1001')

    expect(within(rowOf('K-1001')).getByText('+41 79 111 22 33')).toBeInTheDocument()
    expect(within(rowOf('K-1001')).getByLabelText(i18n.t('contactsList.phonePreferred'))).toBeInTheDocument()
    expect(within(rowOf('K-1002')).getByText('+41 31 222 33 44')).toBeInTheDocument()
    expect(within(rowOf('K-1002')).queryByLabelText(i18n.t('contactsList.phonePreferred'))).toBeNull()
  })
})
