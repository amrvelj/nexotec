// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { ALL_GATED_CAPABILITIES, ALL_READABLE_MODULES, installFakeBackend, type FakeRoute } from '../../../test/fakeBackend'
import type { SalesOfferRead } from '../../../api/types'
import { OfferDetailContent } from './OfferDetailPage'
import { SalesListPage } from './SalesListPage'

// KAN-921 PR-1 — «Vertrag erstellen» on an open offer: the sent offer's
// primary and the Sales list's offer row menu, one definition (ADR-061). It
// POSTs `{offerId}` under an Idempotency-Key and opens the new contract; a
// cancelled offer, a draft and an offer with a live contract say why it is
// disabled; a role that may not write contracts does not see it (ADR-104).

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

const OFFER = {
  id: 'o1',
  offerNumber: 'O-2026-0021',
  status: 'open',
  version: 4,
  vehicleLabel: 'Škoda Octavia Combi',
  ownerUserId: 'user-1',
  ownerLabel: 'Test User',
  liveContractId: null,
  liveContractNumber: null,
} as unknown as SalesOfferRead

const session = (writableCapabilities: string[]): FakeRoute => ({
  method: 'GET',
  match: /\/auth\/me$/,
  handler: () => ({
    user: { id: 'user-1', firstName: 'Test', lastName: 'User', email: 'test@example.ch', accessRoles: [] },
    activeDealership: { id: 'd-1', legalName: 'Garage Nord AG' },
    memberships: [{ id: 'd-1', legalName: 'Garage Nord AG' }],
    entitlements: ['sales'],
    readableModules: ALL_READABLE_MODULES,
    writableCapabilities,
  }),
})

const WITHOUT_CONTRACTS = ALL_GATED_CAPABILITIES.filter((c) => c !== 'sales_contracts')

function detail(offer: Partial<SalesOfferRead> = {}, routes: FakeRoute[] = [], capabilities = ALL_GATED_CAPABILITIES) {
  return installFakeBackend([
    session(capabilities),
    { method: 'GET', match: /^\/sales\/offers\/o1$/, handler: () => ({ ...OFFER, ...offer }) },
    { match: /^\/sales\/offers\/o1\/documents$/, handler: () => ({ items: [], nextCursor: null }) },
    { match: /^\/sales\/offers\/o1\/versions$/, handler: () => ({ items: [] }) },
    { match: /^\/contacts\/advisor-options$/, handler: () => ({ items: [{ id: 'user-1', label: 'Test User' }] }) },
    ...routes,
  ])
}

function renderDetail() {
  return renderWithProviders(
    <Routes>
      <Route path="/sales/offers/:id" element={<OfferDetailContent offerId="o1" />} />
      <Route path="/sales/contracts/:id" element={<p>contract opened</p>} />
    </Routes>,
    { route: '/sales/offers/o1' },
  )
}

const createContract = () => i18n.t('offerDetail.actions.createContract')

afterEach(async () => {
  await i18n.changeLanguage('de')
})

describe('the sent offer — «Vertrag erstellen» is its primary (KAN-921)', () => {
  it('creates the contract from the offer under a key and opens it; «Offerte kopieren» is the alternative', async () => {
    const user = userEvent.setup()
    const backend = detail({}, [
      { method: 'POST', match: /^\/sales\/contracts$/, handler: () => ({ __status: 201, body: { id: 'k1', contractNumber: 'V-2026-0004' } }) },
    ])
    renderDetail()

    const primary = await screen.findByRole('button', { name: createContract() })
    expect(screen.getByRole('button', { name: i18n.t('offerDetail.actions.copy') })).toBeEnabled()
    await user.click(primary)

    expect(await screen.findByText('contract opened')).toBeInTheDocument()
    const [call] = backend.callsTo(/^\/sales\/contracts$/, 'POST')
    expect(call.body).toEqual({ offerId: 'o1' })
    expect(call.headers.get('Idempotency-Key')).toBeTruthy()
  })

  it('says a refusal in the UI language, and the retry carries the same key', async () => {
    const user = userEvent.setup()
    const backend = detail({}, [
      {
        method: 'POST',
        match: /^\/sales\/contracts$/,
        handler: () => ({
          __status: 409,
          body: { error: { code: 'conflict', message: 'Offer already has a contract', details: { reason: 'offer_already_contracted', contractNumber: 'V-2026-0003' } } },
        }),
      },
    ])
    renderDetail()

    await user.click(await screen.findByRole('button', { name: createContract() }))
    expect(await screen.findByRole('alert')).toHaveTextContent(i18n.t('apiRefusal.reasons.offer_already_contracted'))
    await waitFor(() => expect(screen.getByRole('button', { name: createContract() })).toBeEnabled())
    await user.click(screen.getByRole('button', { name: createContract() }))

    await waitFor(() => expect(backend.callsTo(/^\/sales\/contracts$/, 'POST')).toHaveLength(2))
    const [first, second] = backend.callsTo(/^\/sales\/contracts$/, 'POST').map((c) => c.headers.get('Idempotency-Key'))
    expect(second).toBe(first)
  })

  it('names the contract that holds the car, a link to it (KAN-1588)', async () => {
    const user = userEvent.setup()
    detail({}, [
      {
        method: 'POST',
        match: /^\/sales\/contracts$/,
        handler: () => ({ __status: 409, body: { error: { code: 'conflict', message: 'x', details: { reason: 'vehicle_reserved', reservedByContractId: 'k7', reservedByContractNumber: 'V-000007' } } } }),
      },
    ])
    renderDetail()

    await user.click(await screen.findByRole('button', { name: createContract() }))
    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent(i18n.t('apiRefusal.reasons.vehicle_reserved', { contractNumber: 'V-000007' }))
    expect(within(alert).getByRole('link', { name: 'V-000007' })).toHaveAttribute('href', '/sales/contracts/k7')
  })

  it.each([
    ['an offer with a live contract', { liveContractId: 'k7', liveContractNumber: 'V-2026-0007' }, () => i18n.t('offerDetail.createContractDisabled.liveContract', { contractNumber: 'V-2026-0007' }), () => i18n.t('offerDetail.actions.openContract')],
    ['a cancelled offer', { status: 'cancelled' }, () => i18n.t('offerDetail.createContractDisabled.cancelled'), () => i18n.t('offerDetail.actions.copy')],
  ])('is disabled on %s, and the overflow says why; the primary is the useful action (KAN-944)', async (_name, offer, reason, primary) => {
    const user = userEvent.setup()
    detail(offer as Partial<SalesOfferRead>)
    renderDetail()

    expect((await screen.findAllByRole('button', { name: primary() })).length).toBeGreaterThan(0)
    expect(screen.queryByRole('button', { name: createContract() })).toBeNull()
    await user.click(screen.getByRole('button', { name: i18n.t('common.moreActions') }))
    const item = await screen.findByRole('menuitem', { name: new RegExp(createContract()) })
    expect(item).toBeDisabled()
    expect(item).toHaveTextContent(reason())
  })

  it('is not offered to a role that may not write contracts; the copy stays the primary', async () => {
    detail({}, [], WITHOUT_CONTRACTS)
    renderDetail()

    expect(await screen.findByRole('button', { name: i18n.t('offerDetail.actions.copy') })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: createContract() })).toBeNull()
  })

  it('reads in French', async () => {
    await i18n.changeLanguage('fr')
    detail()
    renderDetail()

    expect(await screen.findByRole('button', { name: 'Créer un contrat' })).toBeEnabled()
  })
})

const deal = (overrides: Record<string, unknown>) => ({
  id: 'd-1',
  entityType: 'offer',
  number: 'O-2026-0009',
  status: 'open',
  offerId: 'o-9',
  offerNumber: 'O-2026-0009',
  contractId: null,
  contractNumber: null,
  contactId: null,
  contactLabel: 'Ursula Vogt',
  contactLocality: null,
  vehicleLabel: 'VW Golf',
  ownerUserId: 'user-1',
  ownerLabel: 'Test User',
  grossPrice: '25000.00',
  margin: null,
  documentsCount: 1,
  createdAt: '2026-10-01T10:00:00Z',
  updatedAt: '2026-10-02T10:00:00Z',
  ...overrides,
})
const page = (items: unknown[]) => ({ items, nextCursor: null, total: items.length, totalIsEstimate: false })

function list(rows: unknown[], routes: FakeRoute[] = [], capabilities = ALL_GATED_CAPABILITIES) {
  const backend = installFakeBackend([
    session(capabilities),
    { match: /^\/sales\/deals$/, handler: () => page(rows) },
    ...routes,
  ])
  renderWithProviders(
    <Routes>
      <Route path="/sales" element={<SalesListPage />} />
      <Route path="/sales/contracts/:id" element={<p>contract opened</p>} />
    </Routes>,
    { route: '/sales' },
  )
  return backend
}

describe('the Sales list — «Vertrag erstellen» in an offer row menu (KAN-921)', () => {
  it('creates the contract from the row offer and opens it', async () => {
    const user = userEvent.setup()
    const backend = list([deal({})], [
      { method: 'POST', match: /^\/sales\/contracts$/, handler: () => ({ __status: 201, body: { id: 'k9', contractNumber: 'V-2026-0009' } }) },
    ])

    await screen.findByText('Ursula Vogt')
    await user.click(screen.getByRole('button', { name: 'Zeilenaktionen' }))
    await user.click(await screen.findByRole('menuitem', { name: new RegExp(createContract()) }))

    expect(await screen.findByText('contract opened')).toBeInTheDocument()
    expect(backend.callsTo(/^\/sales\/contracts$/, 'POST')[0].body).toEqual({ offerId: 'o-9' })
  })

  it('is disabled with its reason on a cancelled offer, and a contract row has none', async () => {
    const user = userEvent.setup()
    list([
      deal({ status: 'cancelled' }),
      deal({ id: 'd-2', entityType: 'contract', status: 'pending', contractId: 'k2', contractNumber: 'V-2026-0002', number: 'V-2026-0002', contactLabel: 'Beat Brunner' }),
    ])

    await screen.findByText('Ursula Vogt')
    const [offerRow, contractRow] = screen.getAllByRole('button', { name: 'Zeilenaktionen' })
    await user.click(offerRow)
    const item = await screen.findByRole('menuitem', { name: new RegExp(createContract()) })
    expect(item).toBeDisabled()
    expect(item).toHaveTextContent(i18n.t('offerDetail.createContractDisabled.cancelled'))
    await user.keyboard('{Escape}')

    await user.click(contractRow)
    await screen.findByRole('menuitem', { name: new RegExp(i18n.t('salesList.rowActions.open')) })
    expect(screen.queryByRole('menuitem', { name: new RegExp(createContract()) })).toBeNull()
  })

  it('is not offered to a role that may not write contracts', async () => {
    const user = userEvent.setup()
    list([deal({})], [], WITHOUT_CONTRACTS)

    await screen.findByText('Ursula Vogt')
    await user.click(screen.getByRole('button', { name: 'Zeilenaktionen' }))
    await screen.findByRole('menuitem', { name: new RegExp(i18n.t('salesList.rowActions.open')) })
    expect(screen.queryByRole('menuitem', { name: new RegExp(createContract()) })).toBeNull()
  })
})
