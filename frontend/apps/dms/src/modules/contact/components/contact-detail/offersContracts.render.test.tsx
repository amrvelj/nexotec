// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../../i18n'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { installFakeBackend, status, type FakeBackend } from '../../../../test/fakeBackend'
import { contact } from '../../../../test/fixtures'
import { ContactDetailPage } from '../../pages/ContactDetailPage'
import { toContactDealRows } from './OffersContractsTab'
import { buildDealRowActions } from '../../../sales'
import type { SalesContractRead, SalesOfferRead } from '../../../../api/types'

// KAN-45 / FR-06 tab 3, ADR-050 — the "Transactions" tab read the retired
// `transaction` table; it is now "Offers & contracts", the Sales grid
// embedded and filtered by this contact.
//
// NOTE: ui-kit's DataGrid virtualises its rows, and jsdom gives the scroll
// container 0 height, so cell text never renders in these tests. We assert
// the grid's own `aria-rowcount` and the tab-count badge instead — the
// same approach the ContactsListPage render tests take (headers only).

const offer = (over: Partial<SalesOfferRead> = {}): SalesOfferRead =>
  ({
    id: 'o1',
    offerNumber: 'O-000001',
    status: 'open',
    contactId: 'c1',
    contactLabel: 'Anna Muster',
    vehicleLabel: 'VW Golf',
    grossPrice: '32000.00',
    margin: null,
    updatedAt: '2026-02-01T10:00:00Z',
    ...over,
  }) as SalesOfferRead

const contract = (over: Partial<SalesContractRead> = {}): SalesContractRead =>
  ({
    id: 'k1',
    contractNumber: 'C-000001',
    offerId: null,
    status: 'confirmed',
    contactId: 'c1',
    contactLabel: 'Anna Muster',
    vehicleLabel: 'Audi A3',
    grossPrice: '41000.00',
    margin: null,
    updatedAt: '2026-03-01T10:00:00Z',
    ...over,
  }) as SalesContractRead

// --- the row model (pure) --------------------------------------------------

describe('toContactDealRows (KAN-45)', () => {
  it('merges offers and contracts, newest first', () => {
    const rows = toContactDealRows([offer()], [contract()])
    expect(rows.map((r) => r.number)).toEqual(['C-000001', 'O-000001'])
    expect(rows.map((r) => r.entityType)).toEqual(['contract', 'offer'])
    expect(rows[1].href).toBe('/sales/offers/o1')
    expect(rows[0].href).toBe('/sales/contracts/k1')
  })

  it('folds an offer that became a contract into the one contract row', () => {
    const rows = toContactDealRows([offer({ id: 'o1' })], [contract({ id: 'k1', offerId: 'o1' })])
    expect(rows.map((r) => r.number)).toEqual(['C-000001'])
  })

  it('is empty for a contact with neither', () => {
    expect(toContactDealRows([], [])).toEqual([])
  })

  // KAN-928 — a cancelled contract row offers «Wieder öffnen», disabled with its
  // reason when the contract was signed: the row carries the contract's `signedAt`.
  it('carries a contract row\'s signature into the row menu\'s «Wieder öffnen»', () => {
    const t = i18n.t.bind(i18n) as unknown as (key: string, options?: Record<string, unknown>) => string
    const handlers = {
      currentUserId: 'user-1',
      onOpen: () => {},
      onTakeOver: () => {},
      canCreateContract: true,
      creatingContract: false,
      onCreateContract: () => {},
      canWriteContracts: true,
      onReopenContract: () => {},
    }
    const reopenOf = (signedAt: string | null) => {
      const [row] = toContactDealRows([], [contract({ status: 'cancelled', signedAt } as Partial<SalesContractRead>)])
      expect(row.contractSignedAt).toBe(signedAt)
      return buildDealRowActions(t, row, handlers).edit?.find((a) => a.label === i18n.t('contractDetail.actions.reopen'))
    }
    expect(reopenOf(null)?.disabled).toBe(false)
    const signed = reopenOf('2026-12-01T10:00:00Z')
    expect(signed?.disabled).toBe(true)
    expect(signed?.disabledReason).toBe(i18n.t('contractDetail.reopenDisabled.signed'))
  })
})

// --- the embedded grid ---------------------------------------------------

function install(
  offers: SalesOfferRead[],
  contracts: SalesContractRead[],
  { failFirstOffer = false, failFirstContract = false } = {},
): FakeBackend {
  let offerPosts = 0
  let contractPosts = 0
  return installFakeBackend([
    { match: /^\/contacts\/c1$/, handler: () => contact({ id: 'c1' }) },
    { match: /^\/contacts\/c1\/phones$/, handler: () => ({ items: [] }) },
    { match: /^\/contacts\/c1\/emails$/, handler: () => ({ items: [] }) },
    { match: /^\/contacts\/c1\/vehicles$/, handler: () => ({ items: [], nextCursor: null }) },
    { match: /^\/contacts\/c1\/external-ids$/, handler: () => ({ items: [], nextCursor: null }) },
    { match: /^\/contacts\/c1\/audit-log$/, handler: () => ({ items: [], nextCursor: null }) },
    {
      method: 'GET',
      match: /^\/sales\/offers$/,
      handler: () => ({ items: offers, nextCursor: null, total: offers.length, totalIsEstimate: false }),
    },
    {
      method: 'GET',
      match: /^\/sales\/contracts$/,
      handler: () => ({ items: contracts, nextCursor: null, total: contracts.length, totalIsEstimate: false }),
    },
    {
      method: 'POST',
      match: /^\/sales\/offers$/,
      handler: () => {
        offerPosts += 1
        if (failFirstOffer && offerPosts === 1) {
          return status(503, { error: { code: 'unavailable', message: 'Number range unavailable', details: null } })
        }
        return { id: 'new-offer', offerNumber: 'O-000009', version: 1 }
      },
    },
    { method: 'PATCH', match: /^\/sales\/offers\/new-offer$/, handler: (req) => ({ id: 'new-offer', ...(req.body as object) }) },
    // KAN-58 — one POST is the whole flow (ContractCreate takes contactId
    // directly), unlike the offer's POST-then-PATCH above.
    {
      method: 'POST',
      match: /^\/sales\/contracts$/,
      handler: () => {
        contractPosts += 1
        if (failFirstContract && contractPosts === 1) throw new TypeError('Failed to fetch')
        return { id: 'new-contract', contractNumber: 'C-000009', version: 1 }
      },
    },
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

const tabButton = () =>
  screen.getByRole('tab', { name: new RegExp(i18n.t('contactDetail.tabs.offersContracts')) })

describe('contact 360 — offers & contracts tab (KAN-45)', () => {
  it('renders the Sales grid columns and both kinds of row, tab count = their sum', async () => {
    install([offer()], [contract()])
    renderDetail()

    // "the same grid the Sales overview uses" — its column set.
    expect(await screen.findByRole('columnheader', { name: i18n.t('salesList.columns.number') })).toBeInTheDocument()
    expect(screen.getByRole('columnheader', { name: i18n.t('salesList.columns.type') })).toBeInTheDocument()

    await waitFor(() =>
      expect(screen.getByRole('table').getAttribute('aria-rowcount')).toBe('2'),
    )
    await waitFor(() => expect(within(tabButton()).getByText('2')).toBeInTheDocument())
  })

  it('an offer that became a contract counts once', async () => {
    install([offer({ id: 'o1' })], [contract({ id: 'k1', offerId: 'o1' })])
    renderDetail()

    await waitFor(() => expect(screen.getByRole('table').getAttribute('aria-rowcount')).toBe('1'))
    await waitFor(() => expect(within(tabButton()).getByText('1')).toBeInTheDocument())
  })

  it('a contact with neither shows the empty state, and New offer works', async () => {
    const backend = install([], [])
    renderDetail()
    const user = userEvent.setup()

    const emptyState = (
      await screen.findByText(i18n.t('contactDetail.offersContracts.emptyState.title'))
    ).parentElement as HTMLElement

    await user.click(within(emptyState).getByRole('button', { name: i18n.t('salesList.newOffer') }))
    await waitFor(() => expect(backend.callsTo(/^\/sales\/offers$/, 'POST')).toHaveLength(1))
    // KAN-266 — the create carries an Idempotency-Key.
    expect(backend.callsTo(/^\/sales\/offers$/, 'POST')[0].headers.get('Idempotency-Key')).toBeTruthy()
  })

  // KAN-58 — the empty state's own "New contract" entry point, beside "New
  // offer" above. The fixture contact carries neither do-not-contact nor
  // a credit block, so the button is enabled from the start (no disabled
  // precedence to exercise here — that's blockingFactsStrip's job for the
  // header/overflow surface).
  it('a contact with neither shows the empty state, and New contract works', async () => {
    const backend = install([], [])
    renderDetail()
    const user = userEvent.setup()

    const emptyState = (
      await screen.findByText(i18n.t('contactDetail.offersContracts.emptyState.title'))
    ).parentElement as HTMLElement

    const newContractButton = within(emptyState).getByRole('button', { name: i18n.t('contactRowMenu.newContract') })
    expect(newContractButton).toBeEnabled()

    await user.click(newContractButton)
    await waitFor(() => expect(backend.callsTo(/^\/sales\/contracts$/, 'POST')).toHaveLength(1))
    expect(backend.callsTo(/^\/sales\/contracts$/, 'POST')[0].body).toEqual({ contactId: 'c1' })
    expect(backend.callsTo(/^\/sales\/contracts$/, 'POST')[0].headers.get('Idempotency-Key')).toBeTruthy()
  })

  it('does not call the retired /transactions endpoint', async () => {
    const backend = install([offer()], [])
    renderDetail()
    await screen.findByRole('columnheader', { name: i18n.t('salesList.columns.number') })
    expect(backend.callsTo(/\/transactions/)).toHaveLength(0)
  })
})

// KAN-273 — a failed create from the contact says so; the retry carries
// the failed request's Idempotency-Key.
describe('contact 360 — a failed new offer or contract says so (KAN-273)', () => {
  const emptyState = async () =>
    (await screen.findByText(i18n.t('contactDetail.offersContracts.emptyState.title'))).parentElement as HTMLElement
  const keys = (backend: FakeBackend, pattern: RegExp) =>
    backend.callsTo(pattern, 'POST').map((call) => call.headers.get('Idempotency-Key'))

  it('a refused new offer is said in the UI language, and the retry reuses the key', async () => {
    const backend = install([], [], { failFirstOffer: true })
    renderDetail()
    const user = userEvent.setup()
    const newOffer = async () =>
      user.click(within(await emptyState()).getByRole('button', { name: i18n.t('salesList.newOffer') }))

    await newOffer()
    expect((await screen.findByRole('alert')).textContent).toBe(i18n.t('contactDetail.errors.createOfferFailed'))

    await newOffer()
    await waitFor(() => expect(keys(backend, /^\/sales\/offers$/)).toHaveLength(2))
    await waitFor(() => expect(backend.callsTo(/^\/sales\/offers\/new-offer$/, 'PATCH')).toHaveLength(1))

    const [failedKey, retryKey] = keys(backend, /^\/sales\/offers$/)
    expect(failedKey).toBeTruthy()
    expect(retryKey).toBe(failedKey)
  })

  it('a dropped new contract shows a translated message, and the retry reuses the key', async () => {
    await i18n.changeLanguage('fr')
    try {
      const backend = install([], [], { failFirstContract: true })
      renderDetail()
      const user = userEvent.setup()
      const newContract = async () =>
        user.click(within(await emptyState()).getByRole('button', { name: i18n.t('contactRowMenu.newContract') }))

      await newContract()
      expect((await screen.findByRole('alert')).textContent).toBe(i18n.t('contactDetail.errors.createContractFailed'))

      await waitFor(() =>
        expect(within(screen.getByText(i18n.t('contactDetail.offersContracts.emptyState.title')).parentElement as HTMLElement)
          .getByRole('button', { name: i18n.t('contactRowMenu.newContract') })).toBeEnabled(),
      )
      await newContract()
      await waitFor(() => expect(keys(backend, /^\/sales\/contracts$/)).toHaveLength(2))

      const [failedKey, retryKey] = keys(backend, /^\/sales\/contracts$/)
      expect(failedKey).toBeTruthy()
      expect(retryKey).toBe(failedKey)
    } finally {
      await i18n.changeLanguage('de')
    }
  })
})
