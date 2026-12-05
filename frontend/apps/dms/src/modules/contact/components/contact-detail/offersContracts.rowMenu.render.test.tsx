// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../../i18n'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { installFakeBackend, type FakeBackend, type FakeRequest } from '../../../../test/fakeBackend'
import { contact } from '../../../../test/fixtures'
import { ContactDetailPage } from '../../pages/ContactDetailPage'

// KAN-953 — Contact 360's «Offerten & Verträge»: every row carries the Sales
// list's row menu (dealRowMenu.tsx, ADR-061), and both reads page with the
// cursor, so a contact with more than one page of deals is shown whole.

// jsdom has no layout → TanStack Virtual renders zero rows; render them all.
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

const offer = (id: string, over: Record<string, unknown> = {}) => ({
  id, offerNumber: `O-${id}`, status: 'open', contactId: 'c1', contactLabel: 'Anna Muster', vehicleLabel: 'VW Golf',
  grossPrice: '32000.00', margin: null, updatedAt: '2026-02-01T10:00:00Z', ownerUserId: null, ownerLabel: null, ...over,
})

function install(offerPages: unknown[][], contracts: unknown[] = []): FakeBackend {
  const offersPage = (req: FakeRequest) => {
    const index = Number(req.params.get('cursor') ?? '0')
    return { items: offerPages[index], nextCursor: index + 1 < offerPages.length ? String(index + 1) : null, total: null, totalIsEstimate: true }
  }
  return installFakeBackend([
    { match: /^\/contacts\/c1$/, handler: () => contact({ id: 'c1' }) },
    { match: /^\/contacts\/c1\/phones$/, handler: () => ({ items: [] }) },
    { match: /^\/contacts\/c1\/emails$/, handler: () => ({ items: [] }) },
    { match: /^\/contacts\/c1\/vehicles$/, handler: () => ({ items: [], nextCursor: null }) },
    { match: /^\/contacts\/c1\/external-ids$/, handler: () => ({ items: [], nextCursor: null }) },
    { match: /^\/contacts\/c1\/audit-log$/, handler: () => ({ items: [], nextCursor: null }) },
    { method: 'GET', match: /^\/sales\/offers$/, handler: offersPage },
    { method: 'GET', match: /^\/sales\/contracts$/, handler: () => ({ items: contracts, nextCursor: null, total: contracts.length, totalIsEstimate: false }) },
  ])
}

function renderDetail() {
  renderWithProviders(
    <Routes>
      <Route path="/contacts/:id" element={<ContactDetailPage />} />
    </Routes>,
    { route: '/contacts/c1?tab=offersContracts' },
  )
}

describe('Contact 360 — the deals grid row menu and paging (KAN-953)', () => {
  it('an offer row carries the Sales list menu: «Öffnen», «Übernehmen», «Vertrag erstellen», in that order', async () => {
    const user = userEvent.setup()
    install([[offer('o1')]])
    renderDetail()

    const [trigger] = await screen.findAllByRole('button', { name: i18n.t('common.rowActionsLabel') })
    await user.click(trigger)

    const items = (await screen.findAllByRole('menuitem')).map((item) => item.textContent)
    expect(items).toEqual([
      i18n.t('salesList.rowActions.open'),
      i18n.t('dealOwner.takeOver'),
      i18n.t('offerDetail.actions.createContract'),
    ])
  })

  it('a contracted offer row names its contract on «Übernehmen» and «Vertrag erstellen», as the Sales list does', async () => {
    const user = userEvent.setup()
    install([[offer('o1', { liveContractNumber: 'V-000007', liveContractId: 'k9' })]])
    renderDetail()

    const [trigger] = await screen.findAllByRole('button', { name: i18n.t('common.rowActionsLabel') })
    await user.click(trigger)

    const reason = i18n.t('dealOwner.takeOverDisabled.liveContract', { contractNumber: 'V-000007' })
    expect(await screen.findByText(reason)).toBeInTheDocument()
    expect(screen.getByText(i18n.t('offerDetail.createContractDisabled.liveContract', { contractNumber: 'V-000007' }))).toBeInTheDocument()
  })

  it('reads every page of offers with the cursor, so no deal is cut off', async () => {
    const page1 = Array.from({ length: 100 }, (_, i) => offer(`a${i}`))
    const page2 = [offer('b0'), offer('b1')]
    const backend = install([page1, page2])
    renderDetail()

    await waitFor(() => expect(screen.getByRole('table').getAttribute('aria-rowcount')).toBe('102'))
    const calls = backend.callsTo(/^\/sales\/offers$/, 'GET')
    expect(calls.map((c) => c.params.get('cursor'))).toEqual([null, '1'])
    expect(calls.every((c) => c.params.get('limit') === '100' && c.params.get('contactId') === 'c1')).toBe(true)
  })
})
