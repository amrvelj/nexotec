// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { ALL_GATED_CAPABILITIES, ALL_READABLE_MODULES, installFakeBackend, type FakeRoute } from '../../../test/fakeBackend'
import type { SalesContractRead } from '../../../api/types'
import { ContractDetailContent } from './ContractDetailPage'
import { SalesListPage } from './SalesListPage'

// KAN-928 (FR-S-10; Anto, 2026-12-11, option 1) — «Wieder öffnen» on a
// cancelled contract: its overflow and its row in the Sales list, one
// definition (ADR-061). It POSTs with If-Match. A contract signed and then
// cancelled stays closed: the entry is disabled with the reason before the
// click. A contract that is not cancelled does not offer it; a role that may
// not write contracts does not see it (ADR-104). A refusal is said in the UI
// language.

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
  id: 'k1',
  contractNumber: 'C-000001',
  offerId: 'o1',
  offerNumber: 'O-000001',
  status: 'cancelled',
  version: 4,
  signedAt: null,
  contactId: 'cust-1',
  contactLabel: 'Ursula Vogt',
  vehicleSource: 'manual',
  vehicleLabel: 'Seat Leon',
  grossPrice: '32000.00',
  tradeInValue: null,
  payable: null,
  margin: null,
  financing: null,
  ownerUserId: 'user-1',
  ownerLabel: 'Test User',
} as unknown as SalesContractRead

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
const reopen = () => i18n.t('contractDetail.actions.reopen')

function detail(contract: Partial<SalesContractRead> = {}, routes: FakeRoute[] = [], capabilities = ALL_GATED_CAPABILITIES) {
  return installFakeBackend([
    session(capabilities),
    { method: 'GET', match: /^\/sales\/contracts\/k1$/, handler: () => ({ ...CANCELLED, ...contract }) },
    { match: /^\/sales\/contracts\/k1\/documents$/, handler: () => ({ items: [], nextCursor: null }) },
    { match: /^\/sales\/contracts\/k1\/versions$/, handler: () => ({ items: [] }) },
    { match: /^\/contacts\/cust-1$/, handler: () => ({ id: 'cust-1', lifecycleStatus: 'active', address: {} }) },
    { match: /^\/contacts\/advisor-options$/, handler: () => ({ items: [{ id: 'user-1', label: 'Test User' }] }) },
    ...routes,
  ])
}

function renderDetail() {
  return renderWithProviders(
    <Routes>
      <Route path="/sales/contracts/:id" element={<ContractDetailContent contractId="k1" />} />
    </Routes>,
    { route: '/sales/contracts/k1' },
  )
}

async function openOverflow(user: ReturnType<typeof userEvent.setup>) {
  await user.click(await screen.findByRole('button', { name: i18n.t('common.moreActions') }))
  await screen.findByRole('menuitem', { name: new RegExp(i18n.t('dealOwner.takeOver')) })
}

afterEach(async () => {
  await i18n.changeLanguage('de')
})

describe('a cancelled contract — «Wieder öffnen» in its overflow (KAN-928)', () => {
  it('reopens a contract cancelled before signing, with its version', async () => {
    const user = userEvent.setup()
    const backend = detail({}, [
      { method: 'POST', match: /^\/sales\/contracts\/k1\/reopen$/, handler: () => ({ ...CANCELLED, status: 'pending', version: 5 }) },
    ])
    renderDetail()

    await openOverflow(user)
    await user.click(screen.getByRole('menuitem', { name: new RegExp(reopen()) }))

    await waitFor(() => expect(backend.callsTo(/^\/sales\/contracts\/k1\/reopen$/, 'POST')).toHaveLength(1))
    const [call] = backend.callsTo(/^\/sales\/contracts\/k1\/reopen$/, 'POST')
    expect(call.headers.get('If-Match')).toBe('4')
    expect(call.headers.get('Idempotency-Key')).toBeTruthy()
  })

  it('is disabled with its reason on a contract signed and then cancelled', async () => {
    const user = userEvent.setup()
    const backend = detail({ signedAt: '2026-12-01T10:00:00Z' })
    renderDetail()

    await openOverflow(user)
    const item = screen.getByRole('menuitem', { name: new RegExp(reopen()) })
    expect(item).toBeDisabled()
    expect(screen.getByText(i18n.t('contractDetail.reopenDisabled.signed'))).toBeInTheDocument()
    expect(backend.callsTo(/^\/sales\/contracts\/k1\/reopen$/, 'POST')).toHaveLength(0)
  })

  it('says a refusal in the UI language', async () => {
    const user = userEvent.setup()
    detail({}, [
      {
        method: 'POST',
        match: /^\/sales\/contracts\/k1\/reopen$/,
        handler: () => ({
          __status: 409,
          body: { error: { code: 'conflict', message: 'busy', details: { reason: 'offer_already_contracted', contractNumber: 'C-000002' } } },
        }),
      },
    ])
    renderDetail()

    await openOverflow(user)
    await user.click(screen.getByRole('menuitem', { name: new RegExp(reopen()) }))

    expect(await screen.findByRole('alert')).toHaveTextContent(i18n.t('apiRefusal.reasons.offer_already_contracted'))
  })

  it('says when another contract has the car meanwhile, and names it (KAN-1588)', async () => {
    const user = userEvent.setup()
    detail({}, [
      {
        method: 'POST',
        match: /^\/sales\/contracts\/k1\/reopen$/,
        handler: () => ({ __status: 409, body: { error: { code: 'conflict', message: 'x', details: { reason: 'vehicle_reserved', reservedByContractId: 'k7', reservedByContractNumber: 'V-000007' } } } }),
      },
    ])
    renderDetail()

    await openOverflow(user)
    await user.click(screen.getByRole('menuitem', { name: new RegExp(reopen()) }))

    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent(i18n.t('contractDetail.errors.reopenReserved', { contractNumber: 'V-000007' }))
    expect(within(alert).getByRole('link', { name: 'V-000007' })).toHaveAttribute('href', '/sales/contracts/k7')
  })

  it('says when the car was deleted in stock meanwhile (KAN-1588)', async () => {
    const user = userEvent.setup()
    detail({}, [
      {
        method: 'POST',
        match: /^\/sales\/contracts\/k1\/reopen$/,
        handler: () => ({
          __status: 409,
          body: { error: { code: 'conflict', message: 'x', details: { reason: 'vehicle_removed_from_stock', stockItemId: 's1' } } },
        }),
      },
    ])
    renderDetail()

    await openOverflow(user)
    await user.click(screen.getByRole('menuitem', { name: new RegExp(reopen()) }))

    expect(await screen.findByRole('alert')).toHaveTextContent(i18n.t('contractDetail.errors.reopenCarDeleted'))
  })

  it('is not offered on a pending contract', async () => {
    const user = userEvent.setup()
    detail({ status: 'pending' })
    renderDetail()

    await openOverflow(user)
    expect(screen.queryByRole('menuitem', { name: new RegExp(reopen()) })).toBeNull()
  })

  it('is hidden from a role that may not write contracts', async () => {
    detail({}, [], WITHOUT_CONTRACTS)
    renderDetail()

    // Every entry of a contract's menu writes the contract, so the menu goes with them (KAN-1649).
    await screen.findByText(i18n.t('salesDocuments.empty'))
    expect(screen.queryByRole('button', { name: i18n.t('common.moreActions') })).toBeNull()
  })

  it('reads in French', async () => {
    await i18n.changeLanguage('fr')
    const user = userEvent.setup()
    detail()
    renderDetail()

    await openOverflow(user)
    expect(screen.getByRole('menuitem', { name: /Rouvrir/ })).toBeInTheDocument()
  })
})

const contractRow = (overrides: Record<string, unknown>) => ({
  id: 'k-2',
  entityType: 'contract',
  number: 'C-000002',
  status: 'cancelled',
  offerId: null,
  offerNumber: null,
  contractId: 'k2',
  contractNumber: 'C-000002',
  contractSignedAt: null,
  contactId: null,
  contactLabel: 'Beat Brunner',
  contactLocality: null,
  vehicleLabel: 'VW Golf',
  ownerUserId: 'user-1',
  ownerLabel: 'Test User',
  grossPrice: '25000.00',
  margin: null,
  documentsCount: 0,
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

describe('the Sales list — a cancelled contract row offers «Wieder öffnen» (KAN-928)', () => {
  it('reads the contract for its version, then reopens it', async () => {
    const user = userEvent.setup()
    const backend = list([contractRow({})], [
      { method: 'GET', match: /^\/sales\/contracts\/k2$/, handler: () => ({ ...CANCELLED, id: 'k2', version: 7 }) },
      { method: 'POST', match: /^\/sales\/contracts\/k2\/reopen$/, handler: () => ({ ...CANCELLED, id: 'k2', status: 'pending', version: 8 }) },
    ])

    await screen.findByText('Beat Brunner')
    await user.click(screen.getByRole('button', { name: 'Zeilenaktionen' }))
    const item = await screen.findByRole('menuitem', { name: new RegExp(reopen()) })
    expect(screen.queryByRole('menuitem', { name: new RegExp(i18n.t('offerDetail.actions.delete')) })).toBeNull()
    await user.click(item)

    await waitFor(() => expect(backend.callsTo(/^\/sales\/contracts\/k2\/reopen$/, 'POST')).toHaveLength(1))
    expect(backend.callsTo(/^\/sales\/contracts\/k2\/reopen$/, 'POST')[0].headers.get('If-Match')).toBe('7')
  })

  it('is disabled with its reason on a row whose contract was signed', async () => {
    const user = userEvent.setup()
    list([contractRow({ contractSignedAt: '2026-12-01T10:00:00Z' })])

    await screen.findByText('Beat Brunner')
    await user.click(screen.getByRole('button', { name: 'Zeilenaktionen' }))
    expect(await screen.findByRole('menuitem', { name: new RegExp(reopen()) })).toBeDisabled()
    expect(screen.getByText(i18n.t('contractDetail.reopenDisabled.signed'))).toBeInTheDocument()
  })

  it('is not offered on a pending contract row', async () => {
    const user = userEvent.setup()
    list([contractRow({ status: 'pending' })])

    await screen.findByText('Beat Brunner')
    await user.click(screen.getByRole('button', { name: 'Zeilenaktionen' }))
    await screen.findByRole('menuitem', { name: new RegExp(i18n.t('salesList.rowActions.open')) })
    expect(screen.queryByRole('menuitem', { name: new RegExp(reopen()) })).toBeNull()
  })
})
