// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend } from '../../../test/fakeBackend'
import { SalesListPage } from './SalesListPage'

// KAN-1788 (Anto, 2026-12-27, 1 A): a cancelled contract hands its deal's row back to the offer. Searched by
// the contract's whole number, the row says beside the offer's number why it is there; found by anything
// else, it does not. The server names that contract (`cancelledContractNumber`).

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

const deal = (n: number, cancelledContractNumber: string | null) => ({
  id: `o-${n}`, tenantId: 'dealership-1', entityType: 'offer', number: `O-00000${n}`, status: 'open',
  offerId: `o-${n}`, offerNumber: `O-00000${n}`, contractId: null, contractNumber: null, cancelledContractNumber,
  contactId: 'k-1', contactLabel: 'Ursula Vogt', contactLocality: 'Bern', vehicleLabel: 'VW Golf',
  ownerUserId: 'u-1', ownerLabel: 'Sara Seller', grossPrice: '25000.00', margin: null, documentsCount: 0,
  vehicleChangedAt: null, version: 1, createdAt: '2026-10-01T10:00:00Z', updatedAt: '2026-10-02T10:00:00Z',
})
const page = (items: unknown[]) => ({ items, nextCursor: null, total: items.length, totalIsEstimate: false })

/** As the server answers: the number of a cancelled contract lists its offer, anything else every deal. */
const backend = () =>
  installFakeBackend([
    {
      match: /^\/sales\/deals$/,
      handler: ({ params }) =>
        params.get('q') === 'C-000007' ? page([deal(1, 'C-000007'), deal(2, null)]) : page([deal(1, null), deal(2, null)]),
    },
  ])

const numberCell = async (number: string) => {
  const row = (await within(await screen.findByRole('table')).findByText(number)).closest('[role="row"]') as HTMLElement
  return within(row).getByText(number).closest('[role="cell"]') as HTMLElement
}

afterEach(async () => {
  await i18n.changeLanguage('de')
})

describe('SalesListPage — a deal found by its cancelled contract (KAN-1788)', () => {
  it.each([
    ['de', 'Vertrag C-000007 storniert'],
    ['fr', 'Contrat C-000007 annulé'],
    ['it', 'Contratto C-000007 annullato'],
    ['en', 'Contract C-000007 cancelled'],
  ])('%s: the row says it beside its number, and only that row', async (language, hint) => {
    await i18n.changeLanguage(language)
    backend()
    renderWithProviders(<SalesListPage />, { route: '/sales?q=C-000007' })

    // Named in full on hover too: a user may have drawn the column narrow.
    await waitFor(async () => expect(within(await numberCell('O-000001')).getByText(hint)).toHaveAttribute('title', hint))
    expect(await numberCell('O-000002')).toHaveTextContent(/^O-000002$/)
  })

  it('the search emptied, the row is an offer like any other', async () => {
    const user = userEvent.setup()
    backend()
    renderWithProviders(<SalesListPage />, { route: '/sales?q=C-000007' })
    await screen.findByText('Vertrag C-000007 storniert')

    await user.clear(screen.getByPlaceholderText(i18n.t('salesList.searchPlaceholder')))
    await waitFor(() => expect(screen.queryByText('Vertrag C-000007 storniert')).toBeNull())
    expect(await numberCell('O-000001')).toHaveTextContent(/^O-000001$/)
  })
})
