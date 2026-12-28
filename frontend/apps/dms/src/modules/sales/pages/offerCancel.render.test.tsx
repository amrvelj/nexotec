// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { ALL_GATED_CAPABILITIES, installFakeBackend, type FakeRoute } from '../../../test/fakeBackend'
import type { SalesOfferRead } from '../../../api/types'
import { OfferDetailContent } from './OfferDetailPage'
import { SalesListPage } from './SalesListPage'

// KAN-944 — the sent offer's header after KAN-921 PR-1:
// - «Offerte stornieren» is one action (dealRowMenu.tsx, ADR-061): the sent offer's overflow,
//   the draft workspace's overflow and the Sales list's offer row. It asks for the reason the API
//   takes, is disabled with its reason on an offer with a live contract, hidden without the
//   `sales_offers` write (ADR-104).
// - «Offerte kopieren» is hidden without the `sales_offers` write.
// - A sent offer with a live contract shows the banner with «Vertrag öffnen», and its primary opens
//   the contract; a cancelled offer's primary is «Offerte kopieren».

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
    writableCapabilities,
  }),
})

const READ_ONLY_OFFERS = ALL_GATED_CAPABILITIES.filter((c) => c !== 'sales_offers')

function detail(offer: Partial<SalesOfferRead> = {}, routes: FakeRoute[] = [], capabilities = ALL_GATED_CAPABILITIES) {
  let current = { ...OFFER, ...offer }
  const backend = installFakeBackend([
    session(capabilities),
    ...routes,
    { method: 'GET', match: /^\/sales\/offers\/o1$/, handler: () => current },
    {
      method: 'POST',
      match: /^\/sales\/offers\/o1\/cancel$/,
      handler: () => {
        current = { ...current, status: 'cancelled', version: current.version + 1 } as SalesOfferRead
        return current
      },
    },
    { match: /^\/sales\/offers\/o1\/documents$/, handler: () => ({ items: [], nextCursor: null }) },
    { match: /^\/sales\/offers\/o1\/versions$/, handler: () => ({ items: [] }) },
    { match: /^\/contacts\/advisor-options$/, handler: () => ({ items: [{ id: 'user-1', label: 'Test User' }] }) },
  ])
  renderWithProviders(
    <Routes>
      <Route path="/sales/offers/:id" element={<OfferDetailContent offerId="o1" />} />
      <Route path="/sales/contracts/:id" element={<p>contract opened</p>} />
    </Routes>,
    { route: '/sales/offers/o1' },
  )
  return backend
}

const cancelLabel = () => i18n.t('offerDetail.actions.cancel')
const copyLabel = () => i18n.t('offerDetail.actions.copy')
const openContract = () => i18n.t('offerDetail.actions.openContract')

async function openOverflow(user: ReturnType<typeof userEvent.setup>) {
  await user.click(await screen.findByRole('button', { name: i18n.t('common.moreActions') }))
}

afterEach(async () => {
  await i18n.changeLanguage('de')
})

describe('«Offerte stornieren» on a sent offer (KAN-944)', () => {
  it('asks for the reason, sends it with If-Match and a key, and the cancelled offer’s primary is the copy', async () => {
    const user = userEvent.setup()
    const backend = detail()

    await openOverflow(user)
    await user.click(await screen.findByRole('menuitem', { name: new RegExp(cancelLabel()) }))
    const dialog = await screen.findByRole('dialog', { name: i18n.t('offerDetail.cancelDialog.title', { offerNumber: 'O-2026-0021' }) })

    // Submitted without a reason: says what is missing, sends nothing (KAN-847).
    await user.click(within(dialog).getByRole('button', { name: cancelLabel() }))
    expect(await within(dialog).findByText(i18n.t('offerDetail.cancelDialog.reasonMissing'))).toBeInTheDocument()
    expect(backend.callsTo(/^\/sales\/offers\/o1\/cancel$/, 'POST')).toHaveLength(0)

    await user.type(within(dialog).getByRole('textbox', { name: new RegExp(i18n.t('offerDetail.cancelDialog.reason')) }), 'Kunde hat abgesagt')
    await user.click(within(dialog).getByRole('button', { name: cancelLabel() }))

    await waitFor(() => expect(backend.callsTo(/^\/sales\/offers\/o1\/cancel$/, 'POST')).toHaveLength(1))
    const [call] = backend.callsTo(/^\/sales\/offers\/o1\/cancel$/, 'POST')
    expect(call.body).toEqual({ reason: 'Kunde hat abgesagt' })
    expect(call.headers.get('If-Match')).toBe('4')
    expect(call.headers.get('Idempotency-Key')).toBeTruthy()

    // Cancelled: the useful action is the copy, the primary; «Vertrag erstellen» is no header button.
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    expect(await screen.findByRole('button', { name: copyLabel() })).toBeEnabled()
    expect(screen.queryByRole('button', { name: i18n.t('offerDetail.actions.createContract') })).toBeNull()
  })

  it('is disabled with its reason on an offer with a live contract, whose banner and primary open the contract', async () => {
    const user = userEvent.setup()
    detail({ liveContractId: 'k7', liveContractNumber: 'V-2026-0007' })

    const banner = await screen.findByTestId('offer-detail-live-contract')
    expect(banner).toHaveTextContent(i18n.t('offerDetail.liveContractBanner', { contractNumber: 'V-2026-0007' }))
    expect(within(banner).getByRole('button', { name: openContract() })).toBeEnabled()

    await openOverflow(user)
    const item = await screen.findByRole('menuitem', { name: new RegExp(cancelLabel()) })
    expect(item).toBeDisabled()
    expect(item).toHaveTextContent(i18n.t('offerDetail.cancelDisabled.liveContract', { contractNumber: 'V-2026-0007' }))
    await user.keyboard('{Escape}')

    // The header's primary is «Vertrag öffnen», not a disabled «Vertrag erstellen».
    const primaries = screen.getAllByRole('button', { name: openContract() }).filter((b) => !banner.contains(b))
    expect(primaries).toHaveLength(1)
    expect(screen.queryByRole('button', { name: i18n.t('offerDetail.actions.createContract') })).toBeNull()
    await user.click(primaries[0])
    expect(await screen.findByText('contract opened')).toBeInTheDocument()
  })

  it('neither the cancel nor the copy is shown to a role that may not write offers', async () => {
    const user = userEvent.setup()
    detail({}, [], READ_ONLY_OFFERS)

    expect(await screen.findByRole('button', { name: i18n.t('offerDetail.actions.createContract') })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: copyLabel() })).toBeNull()
    await openOverflow(user)
    await screen.findByRole('menuitem', { name: new RegExp(i18n.t('offerDetail.actions.createContract')) })
    expect(screen.queryByRole('menuitem', { name: new RegExp(cancelLabel()) })).toBeNull()
    // «Übernehmen» writes the offer as well (KAN-1649).
    expect(screen.queryByRole('menuitem', { name: new RegExp(i18n.t('dealOwner.takeOver')) })).toBeNull()
  })

  it('a cancelled offer offers no second cancel', async () => {
    const user = userEvent.setup()
    detail({ status: 'cancelled' })

    expect(await screen.findByRole('button', { name: copyLabel() })).toBeEnabled()
    await openOverflow(user)
    await screen.findByRole('menuitem', { name: new RegExp(i18n.t('offerDetail.actions.reopen')) })
    expect(screen.queryByRole('menuitem', { name: new RegExp(cancelLabel()) })).toBeNull()
  })

  it('reads in French', async () => {
    const user = userEvent.setup()
    await i18n.changeLanguage('fr')
    detail()

    await openOverflow(user)
    expect(await screen.findByRole('menuitem', { name: /Annuler l'offre/ })).toBeEnabled()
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
  const backend = installFakeBackend([session(capabilities), { match: /^\/sales\/deals$/, handler: () => page(rows) }, ...routes])
  renderWithProviders(
    <Routes>
      <Route path="/sales" element={<SalesListPage />} />
    </Routes>,
    { route: '/sales' },
  )
  return backend
}

describe('the Sales list — «Offerte stornieren» in an offer row menu (KAN-944)', () => {
  it('reads the row’s offer for its version and cancels it with the reason', async () => {
    const user = userEvent.setup()
    const backend = list([deal({})], [
      { method: 'GET', match: /^\/sales\/offers\/o-9$/, handler: () => ({ ...OFFER, id: 'o-9', version: 7 }) },
      { method: 'POST', match: /^\/sales\/offers\/o-9\/cancel$/, handler: () => ({ ...OFFER, id: 'o-9', status: 'cancelled', version: 8 }) },
    ])

    await screen.findByText('Ursula Vogt')
    await user.click(screen.getByRole('button', { name: 'Zeilenaktionen' }))
    await user.click(await screen.findByRole('menuitem', { name: new RegExp(cancelLabel()) }))
    const dialog = await screen.findByRole('dialog')
    await user.type(within(dialog).getByRole('textbox'), 'Doppelt erfasst')
    await user.click(within(dialog).getByRole('button', { name: cancelLabel() }))

    await waitFor(() => expect(backend.callsTo(/^\/sales\/offers\/o-9\/cancel$/, 'POST')).toHaveLength(1))
    const [call] = backend.callsTo(/^\/sales\/offers\/o-9\/cancel$/, 'POST')
    expect(call.body).toEqual({ reason: 'Doppelt erfasst' })
    expect(call.headers.get('If-Match')).toBe('7')
  })

  it('a reason typed and abandoned does not come back in the next dialog', async () => {
    const user = userEvent.setup()
    list([deal({}), deal({ id: 'd-2', offerId: 'o-8', number: 'O-2026-0008', offerNumber: 'O-2026-0008', contactLabel: 'Beat Brunner' })])

    await screen.findByText('Ursula Vogt')
    const [first, second] = screen.getAllByRole('button', { name: 'Zeilenaktionen' })
    await user.click(first)
    await user.click(await screen.findByRole('menuitem', { name: new RegExp(cancelLabel()) }))
    await user.type(within(await screen.findByRole('dialog')).getByRole('textbox'), 'Doppelt erfasst')
    await user.click(within(screen.getByRole('dialog')).getByRole('button', { name: i18n.t('common.cancel') }))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())

    await user.click(second)
    await user.click(await screen.findByRole('menuitem', { name: new RegExp(cancelLabel()) }))
    const dialog = await screen.findByRole('dialog', { name: i18n.t('offerDetail.cancelDialog.title', { offerNumber: 'O-2026-0008' }) })
    expect(within(dialog).getByRole('textbox')).toHaveValue('')
  })

  it('is not on a cancelled offer’s row, nor for a role that may not write offers', async () => {
    const user = userEvent.setup()
    list([deal({ status: 'cancelled' })])
    await screen.findByText('Ursula Vogt')
    await user.click(screen.getByRole('button', { name: 'Zeilenaktionen' }))
    await screen.findByRole('menuitem', { name: new RegExp(i18n.t('offerDetail.actions.reopen')) })
    expect(screen.queryByRole('menuitem', { name: new RegExp(cancelLabel()) })).toBeNull()
  })

  it('is hidden without the offers write', async () => {
    const user = userEvent.setup()
    list([deal({})], [], READ_ONLY_OFFERS)
    await screen.findByText('Ursula Vogt')
    await user.click(screen.getByRole('button', { name: 'Zeilenaktionen' }))
    await screen.findByRole('menuitem', { name: new RegExp(i18n.t('salesList.rowActions.open')) })
    expect(screen.queryByRole('menuitem', { name: new RegExp(cancelLabel()) })).toBeNull()
  })
})
