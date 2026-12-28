// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { ALL_GATED_CAPABILITIES, installFakeBackend, type FakeRoute } from '../../../test/fakeBackend'
import type { SalesOfferRead } from '../../../api/types'
import { OfferDetailContent } from './OfferDetailPage'
import { SalesListPage } from './SalesListPage'

// KAN-928 PR-2 (FR-S-10) — «Wieder öffnen» and «Löschen» on a cancelled offer:
// its overflow and its row in the Sales list, one definition (ADR-061). The
// reopen POSTs with If-Match; the delete asks first, sends DELETE with
// If-Match, and the detail leaves for the Sales list. An offer that is not
// cancelled offers neither; a role that may not write offers does not see them
// (ADR-104). A refusal is said in the UI language.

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

const CANCELLED = {
  id: 'o1',
  offerNumber: 'O-2026-0021',
  status: 'cancelled',
  version: 5,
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

const WITHOUT_OFFERS = ALL_GATED_CAPABILITIES.filter((c) => c !== 'sales_offers')
const reopen = () => i18n.t('offerDetail.actions.reopen')
const remove = () => i18n.t('offerDetail.actions.delete')

function detail(offer: Partial<SalesOfferRead> = {}, routes: FakeRoute[] = [], capabilities = ALL_GATED_CAPABILITIES) {
  return installFakeBackend([
    session(capabilities),
    { method: 'GET', match: /^\/sales\/offers\/o1$/, handler: () => ({ ...CANCELLED, ...offer }) },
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
      <Route path="/sales" element={<p>sales list</p>} />
    </Routes>,
    { route: '/sales/offers/o1' },
  )
}

afterEach(async () => {
  await i18n.changeLanguage('de')
})

describe('a cancelled offer — «Wieder öffnen» and «Löschen» in its overflow (KAN-928)', () => {
  it('reopens it with its version', async () => {
    const user = userEvent.setup()
    const backend = detail({}, [
      { method: 'POST', match: /^\/sales\/offers\/o1\/reopen$/, handler: () => ({ ...CANCELLED, status: 'open', version: 6 }) },
    ])
    renderDetail()

    await user.click(await screen.findByRole('button', { name: i18n.t('common.moreActions') }))
    await user.click(await screen.findByRole('menuitem', { name: new RegExp(reopen()) }))

    await waitFor(() => expect(backend.callsTo(/^\/sales\/offers\/o1\/reopen$/, 'POST')).toHaveLength(1))
    const [call] = backend.callsTo(/^\/sales\/offers\/o1\/reopen$/, 'POST')
    expect(call.headers.get('If-Match')).toBe('5')
    expect(call.headers.get('Idempotency-Key')).toBeTruthy()
  })

  it('asks before it deletes, sends DELETE with its version and leaves for the Sales list', async () => {
    const user = userEvent.setup()
    const backend = detail({}, [{ method: 'DELETE', match: /^\/sales\/offers\/o1$/, handler: () => ({ __status: 204, body: null }) }])
    renderDetail()

    await user.click(await screen.findByRole('button', { name: i18n.t('common.moreActions') }))
    await user.click(await screen.findByRole('menuitem', { name: new RegExp(remove()) }))
    expect(await screen.findByText(i18n.t('offerDetail.deleteDialog.title', { offerNumber: 'O-2026-0021' }))).toBeInTheDocument()
    expect(backend.callsTo(/^\/sales\/offers\/o1$/, 'DELETE')).toHaveLength(0)
    await user.click(screen.getByRole('button', { name: remove() }))

    expect(await screen.findByText('sales list')).toBeInTheDocument()
    const [call] = backend.callsTo(/^\/sales\/offers\/o1$/, 'DELETE')
    expect(call.headers.get('If-Match')).toBe('5')
  })

  it('says a refused delete in the UI language and stays on the offer', async () => {
    const user = userEvent.setup()
    detail({}, [
      {
        method: 'DELETE',
        match: /^\/sales\/offers\/o1$/,
        handler: () => ({
          __status: 409,
          body: { error: { code: 'conflict', message: 'kept', details: { reason: 'offer_has_contract_record', contractNumber: 'V-2026-0004' } } },
        }),
      },
    ])
    renderDetail()

    await user.click(await screen.findByRole('button', { name: i18n.t('common.moreActions') }))
    await user.click(await screen.findByRole('menuitem', { name: new RegExp(remove()) }))
    await user.click(await screen.findByRole('button', { name: remove() }))

    expect(await screen.findByRole('alert')).toHaveTextContent(
      i18n.t('apiRefusal.reasons.offer_has_contract_record', { contractNumber: 'V-2026-0004' }),
    )
    expect(screen.queryByText('sales list')).toBeNull()
  })

  it('offers neither on a sent offer', async () => {
    const user = userEvent.setup()
    detail({ status: 'open' })
    renderDetail()

    await user.click(await screen.findByRole('button', { name: i18n.t('common.moreActions') }))
    await screen.findByRole('menuitem', { name: new RegExp(i18n.t('dealOwner.takeOver')) })
    expect(screen.queryByRole('menuitem', { name: new RegExp(reopen()) })).toBeNull()
    expect(screen.queryByRole('menuitem', { name: new RegExp(remove()) })).toBeNull()
  })

  it('offers neither to a role that may not write offers', async () => {
    const user = userEvent.setup()
    detail({}, [], WITHOUT_OFFERS)
    renderDetail()

    await user.click(await screen.findByRole('button', { name: i18n.t('common.moreActions') }))
    await screen.findByRole('menuitem', { name: new RegExp(i18n.t('offerDetail.actions.createContract')) })
    expect(screen.queryByRole('menuitem', { name: new RegExp(reopen()) })).toBeNull()
    expect(screen.queryByRole('menuitem', { name: new RegExp(remove()) })).toBeNull()
    // «Übernehmen» writes the offer as well (KAN-1649).
    expect(screen.queryByRole('menuitem', { name: new RegExp(i18n.t('dealOwner.takeOver')) })).toBeNull()
  })

  it('reads in Italian', async () => {
    await i18n.changeLanguage('it')
    const user = userEvent.setup()
    detail()
    renderDetail()

    await user.click(await screen.findByRole('button', { name: i18n.t('common.moreActions') }))
    expect(await screen.findByRole('menuitem', { name: /Riapri/ })).toBeInTheDocument()
    expect(screen.getByRole('menuitem', { name: /Elimina/ })).toBeInTheDocument()
  })
})

const deal = (overrides: Record<string, unknown>) => ({
  id: 'o-9',
  entityType: 'offer',
  number: 'O-2026-0009',
  status: 'cancelled',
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

function list(rows: unknown[], routes: FakeRoute[] = []) {
  const backend = installFakeBackend([
    session(ALL_GATED_CAPABILITIES),
    { match: /^\/sales\/deals$/, handler: () => page(rows) },
    ...routes,
  ])
  renderWithProviders(
    <Routes>
      <Route path="/sales" element={<SalesListPage />} />
    </Routes>,
    { route: '/sales' },
  )
  return backend
}

describe('the Sales list — a cancelled offer row offers «Wieder öffnen» and «Löschen» (KAN-928)', () => {
  it('reads the offer for its version, then reopens it', async () => {
    const user = userEvent.setup()
    const backend = list([deal({})], [
      { method: 'GET', match: /^\/sales\/offers\/o-9$/, handler: () => ({ ...CANCELLED, id: 'o-9', version: 8 }) },
      { method: 'POST', match: /^\/sales\/offers\/o-9\/reopen$/, handler: () => ({ ...CANCELLED, id: 'o-9', status: 'open', version: 9 }) },
    ])

    await screen.findByText('Ursula Vogt')
    await user.click(screen.getByRole('button', { name: 'Zeilenaktionen' }))
    await user.click(await screen.findByRole('menuitem', { name: new RegExp(reopen()) }))

    await waitFor(() => expect(backend.callsTo(/^\/sales\/offers\/o-9\/reopen$/, 'POST')).toHaveLength(1))
    expect(backend.callsTo(/^\/sales\/offers\/o-9\/reopen$/, 'POST')[0].headers.get('If-Match')).toBe('8')
  })

  it('deletes after the dialog, with the version it read', async () => {
    const user = userEvent.setup()
    const backend = list([deal({})], [
      { method: 'GET', match: /^\/sales\/offers\/o-9$/, handler: () => ({ ...CANCELLED, id: 'o-9', version: 8 }) },
      { method: 'DELETE', match: /^\/sales\/offers\/o-9$/, handler: () => ({ __status: 204, body: null }) },
    ])

    await screen.findByText('Ursula Vogt')
    await user.click(screen.getByRole('button', { name: 'Zeilenaktionen' }))
    await user.click(await screen.findByRole('menuitem', { name: new RegExp(remove()) }))
    expect(await screen.findByText(i18n.t('offerDetail.deleteDialog.title', { offerNumber: 'O-2026-0009' }))).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: remove() }))

    await waitFor(() => expect(backend.callsTo(/^\/sales\/offers\/o-9$/, 'DELETE')).toHaveLength(1))
    expect(backend.callsTo(/^\/sales\/offers\/o-9$/, 'DELETE')[0].headers.get('If-Match')).toBe('8')
  })

  // A cancelled contract row offers the contract's own «Wieder öffnen» since
  // KAN-928's contract half, never «Löschen» (contractReopen.render.test.tsx).
  it('offers neither on an open offer row', async () => {
    const user = userEvent.setup()
    list([deal({ status: 'open' })])

    await screen.findByText('Ursula Vogt')
    for (const button of screen.getAllByRole('button', { name: 'Zeilenaktionen' })) {
      await user.click(button)
      await screen.findByRole('menuitem', { name: new RegExp(i18n.t('salesList.rowActions.open')) })
      expect(screen.queryByRole('menuitem', { name: new RegExp(reopen()) })).toBeNull()
      expect(screen.queryByRole('menuitem', { name: new RegExp(remove()) })).toBeNull()
      await user.keyboard('{Escape}')
    }
  })
})
