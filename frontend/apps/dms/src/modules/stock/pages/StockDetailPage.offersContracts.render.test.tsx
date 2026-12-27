// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { cleanup, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { ALL_ENTITLEMENTS, installFakeBackend, readableModulesOf, readerSession, status, type FakeRoute } from '../../../test/fakeBackend'
import type { StockItemRead } from '../../../api/types'
import { StockDetailPage } from './StockDetailPage'

// KAN-927 (FR-I-10, FR-S-14) — «Offerten & Verträge» on the stock detail: the
// Betrieb's offers and contracts on this one car, read with `stockItemId`, in
// the same grid Contact 360 shows (an offer that became a contract folded
// into it; the row model and its links are toContactDealRows', tested with
// Contact 360). Not shown without the Betrieb's `sales` module.

const ID = 'st-1'
const ITEM = {
  id: ID, stockNumber: 'S-000042', vehicleLabel: 'VW Golf GTI', vin: 'WVWZZZ1KZAW927001', vehicleId: null,
  condition: 'used', lifecycleStatus: 'in_stock', reservationState: 'none', leftStockAt: null, conditionChangeTargets: [],
  inStockAt: '2026-03-02T10:00:00Z', version: 1, createdAt: '2026-03-01T00:00:00Z', updatedAt: '2026-03-01T00:00:00Z',
} as unknown as StockItemRead

const OFFER = {
  id: 'o-1', offerNumber: 'O-000101', status: 'open', contactLabel: 'Didier Perrin', vehicleLabel: 'VW Golf GTI',
  grossPrice: '28000.00', margin: null, updatedAt: '2026-11-02T10:00:00Z',
}
const CONTRACTED_OFFER = { ...OFFER, id: 'o-2', offerNumber: 'O-000102', updatedAt: '2026-11-01T10:00:00Z' }
const CONTRACT = {
  id: 'k-1', contractNumber: 'V-000007', offerId: 'o-2', status: 'confirmed', contactLabel: 'Anna Keller',
  vehicleLabel: 'VW Golf GTI', grossPrice: '27500.00', margin: null, updatedAt: '2026-11-03T10:00:00Z',
}

function session(entitlements: string[]): FakeRoute {
  return {
    method: 'GET',
    match: /\/auth\/me$/,
    handler: () => ({
      user: { id: 'u-1', firstName: 'Mia', lastName: 'Muster', email: 'mia@example.ch', accessRoles: ['sales'], isDealerManager: false },
      activeDealership: { id: 'dealership-1', legalName: 'Test Motors AG' },
      memberships: [{ id: 'dealership-1', legalName: 'Test Motors AG' }],
      entitlements,
      readableModules: readableModulesOf(entitlements),
      writableCapabilities: [],
    }),
  }
}

function install({ entitlements = ALL_ENTITLEMENTS, offers = [OFFER, CONTRACTED_OFFER], contracts = [CONTRACT], refuse = false, signedIn = session(entitlements) } = {}) {
  const page = (items: unknown[]) => ({ items, nextCursor: null, total: items.length, totalIsEstimate: false })
  return installFakeBackend([
    signedIn,
    { method: 'GET', match: new RegExp(`^/inventory/stock-items/${ID}$`), handler: () => ITEM },
    { method: 'GET', match: new RegExp(`^/inventory/stock-items/${ID}/ledger-entries$`), handler: () => ({ items: [] }) },
    {
      method: 'GET',
      match: /^\/sales\/offers$/,
      handler: () => (refuse ? status(403, { error: { code: 'forbidden', message: 'No.', details: null } }) : page(offers)),
    },
    {
      method: 'GET',
      match: /^\/sales\/contracts$/,
      handler: () => (refuse ? status(403, { error: { code: 'forbidden', message: 'No.', details: null } }) : page(contracts)),
    },
  ])
}

function renderPage(route = `/stock/${ID}`) {
  renderWithProviders(
    <Routes>
      <Route path="/stock/:id" element={<StockDetailPage />} />
    </Routes>,
    { route },
  )
}

const tabName = () => new RegExp(i18n.t('stockDetail.tabs.offersContracts'))

afterEach(() => cleanup())

describe('StockDetailPage — «Offerten & Verträge» (KAN-927)', () => {
  it('lists the deals on this car, read by stockItemId, an offer that became a contract shown once', async () => {
    const user = userEvent.setup()
    const backend = install()
    renderPage()

    await user.click(await screen.findByRole('tab', { name: tabName() }))

    // The kit's DataGrid virtualises its rows and jsdom gives it no height,
    // so cell text never renders: the grid's aria-rowcount says how many
    // deals it holds (two, the contracted offer folded into its contract),
    // and the tab's count says the same.
    await waitFor(() => expect(screen.getByRole('table').getAttribute('aria-rowcount')).toBe('2'))
    expect(screen.getByRole('tab', { name: tabName() }).textContent).toContain('2')
    const [offersCall] = backend.callsTo(/^\/sales\/offers$/, 'GET')
    const [contractsCall] = backend.callsTo(/^\/sales\/contracts$/, 'GET')
    expect(offersCall.params.get('stockItemId')).toBe(ID)
    expect(contractsCall.params.get('stockItemId')).toBe(ID)
  })

  it('says the car has none yet, in its own words', async () => {
    const user = userEvent.setup()
    install({ offers: [], contracts: [] })
    renderPage()

    await user.click(await screen.findByRole('tab', { name: tabName() }))

    expect(await screen.findByText(i18n.t('stockDetail.offersContracts.emptyState.title'))).toBeInTheDocument()
    expect(screen.getByText(i18n.t('stockDetail.offersContracts.emptyState.description'))).toBeInTheDocument()
  })

  it('a role closed out since the session was read is told so, not «failed to load»', async () => {
    const user = userEvent.setup()
    install({ refuse: true })
    renderPage()

    await user.click(await screen.findByRole('tab', { name: tabName() }))

    expect(await screen.findByText(i18n.t('stockDetail.errors.offersContractsNotPermitted'))).toBeInTheDocument()
  })

  it('is not shown without the Betrieb’s sales module, and asks Sales nothing', async () => {
    const backend = install({ entitlements: ALL_ENTITLEMENTS.filter((e) => e !== 'sales') })
    // A pasted link to the tab opens the default tab instead (as Contact 360, KAN-377).
    renderPage(`/stock/${ID}?tab=offersContracts`)

    // KAN-1265 PR 14: without Sales the Betrieb reads no stock figures either, so no Wagenbuch.
    await screen.findByRole('tab', { name: i18n.t('stockDetail.tabs.technical') })
    expect(screen.queryByRole('tab', { name: tabName() })).not.toBeInTheDocument()
    expect(screen.getByRole('tab', { name: new RegExp(i18n.t('stockDetail.tabs.details')) }).getAttribute('aria-selected')).toBe('true')
    await waitFor(() => expect(backend.callsTo(/^\/sales\//, 'GET')).toHaveLength(0))
  })

  // KAN-872: the car page reads Verkauf and Bewertungen each only for a user who reads that module.
  it('without a right to read Verkauf the tab is not shown and Sales is asked nothing; the valuations stay', async () => {
    const backend = install({ signedIn: readerSession({ sales: null }) })
    renderPage(`/stock/${ID}?tab=offersContracts`)

    await screen.findByRole('tab', { name: new RegExp(i18n.t('stockDetail.tabs.evaluation')) })
    expect(screen.queryByRole('tab', { name: tabName() })).not.toBeInTheDocument()
    expect(screen.getByRole('tab', { name: new RegExp(i18n.t('stockDetail.tabs.details')) }).getAttribute('aria-selected')).toBe('true')
    expect(backend.callsTo(/^\/sales\//, 'GET')).toHaveLength(0)
  })

  it('without a right to read Bewertungen a pasted link to «Bewertung» opens the default tab and asks for none', async () => {
    const backend = install({ signedIn: readerSession({ valuations: null }) })
    renderPage(`/stock/${ID}?tab=evaluation`)

    await screen.findByRole('tab', { name: tabName() })
    expect(screen.queryByRole('tab', { name: new RegExp(i18n.t('stockDetail.tabs.evaluation')) })).not.toBeInTheDocument()
    expect(screen.getByRole('tab', { name: new RegExp(i18n.t('stockDetail.tabs.details')) }).getAttribute('aria-selected')).toBe('true')
    expect(backend.callsTo(/valuations/, 'GET')).toHaveLength(0)
  })
})
