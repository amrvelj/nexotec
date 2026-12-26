// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import type { QueryClient } from '@tanstack/react-query'
import { createQueryClient } from '../../../api/queryClient'
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { ALL_GATED_CAPABILITIES, installFakeBackend, readableModulesOf, readerSession, status, type FakeRoute } from '../../../test/fakeBackend'
import { contact, contactPage } from '../../../test/fixtures'
import { ContactDetailPage } from './ContactDetailPage'
import { ContactsListPage } from './ContactsListPage'

// KAN-377 (D-A-04): a Betrieb without the sales module gets 404 from every
// `/sales/*` route, so its contact screens neither read offers/contracts nor
// offer "New offer" / "New contract". Presentation only — the 404 stays the
// boundary.
//
// jsdom has no layout, so TanStack Virtual windows down to zero rows and no
// row menu would ever render; the virtualizer is replaced by "render every row".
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

const WORKSHOP_ENTITLEMENTS = ['aftersales', 'parts']

const session = (entitlements: string[]): FakeRoute => ({
  method: 'GET',
  match: /\/auth\/me$/,
  handler: () => ({
    user: {
      id: 'user-1',
      firstName: 'Test',
      lastName: 'User',
      email: 'test@example.ch',
      accessRoles: [],
    },
    activeDealership: { id: 'd-1', legalName: 'Garage Nord AG' },
    memberships: [{ id: 'd-1', legalName: 'Garage Nord AG' }],
    entitlements,
    readableModules: readableModulesOf(entitlements),
    // Everything a screen may ask about: this file is about the entitlement,
    // not the role (KAN-464 PR-2 gates the merge of a contact on one).
    writableCapabilities: ALL_GATED_CAPABILITIES,
  }),
})

/** The two ways a user is without Verkauf: the Betrieb does not hold it (KAN-377), or it is closed
 * to his roles there (KAN-872). */
const WITHOUT_SALES: [string, FakeRoute][] = [
  ['the Betrieb does not hold it', session(WORKSHOP_ENTITLEMENTS)],
  ['it is closed to the role', readerSession({ sales: null })],
]

function installDetail(signedIn: FakeRoute) {
  return installFakeBackend([
    signedIn,
    { match: /^\/contacts\/c1$/, handler: () => contact({ id: 'c1', contactNumber: 'K-1001', lastName: 'Aebi' }) },
    { match: /^\/contacts\/c1\/phones$/, handler: () => ({ items: [] }) },
    { match: /^\/contacts\/c1\/emails$/, handler: () => ({ items: [] }) },
    { match: /^\/contacts\/c1\/vehicles$/, handler: () => ({ items: [], nextCursor: null }) },
    { match: /^\/contacts\/c1\/external-ids$/, handler: () => ({ items: [], nextCursor: null }) },
    { match: /^\/contacts\/c1\/audit-log$/, handler: () => ({ items: [], nextCursor: null }) },
  ])
}

function renderDetail(route = '/contacts/c1', queryClient?: QueryClient) {
  renderWithProviders(
    <Routes>
      <Route path="/contacts/:id" element={<ContactDetailPage />} />
    </Routes>,
    { route, queryClient },
  )
}

const offersTab = () => i18n.t('contactDetail.tabs.offersContracts')
const newOffer = () => new RegExp(i18n.t('contactRowMenu.newOffer'))
const newContract = () => new RegExp(i18n.t('contactRowMenu.newContract'))
// KAN-468 removed «Edit» and its key; the label it had, in DE and EN.
const EDIT = /Bearbeiten|\bEdit\b/

describe('Contact detail without Verkauf (KAN-377, KAN-872)', () => {
  it.each(WITHOUT_SALES)('issues no /sales/* request and shows neither the tab nor a sales action: %s', async (_why, signedIn) => {
    const user = userEvent.setup()
    const backend = installDetail(signedIn)
    renderDetail()

    // The header has rendered, with "Link vehicle" as its primary (KAN-468).
    expect(await screen.findByRole('button', { name: i18n.t('contactRowMenu.linkVehicle') })).toBeInTheDocument()
    await waitFor(() => expect(backend.callsTo(/\/contacts\/c1\/audit-log$/)).not.toHaveLength(0))

    expect(screen.queryByRole('tab', { name: new RegExp(offersTab()) })).toBeNull()
    expect(screen.queryByRole('button', { name: newOffer() })).toBeNull()

    await user.click(screen.getByRole('button', { name: i18n.t('common.moreActions') }))
    expect(await screen.findByRole('menuitem', { name: new RegExp(i18n.t('contactRowMenu.mergeInto')) })).toBeInTheDocument()
    expect(screen.queryByRole('menuitem', { name: newOffer() })).toBeNull()
    expect(screen.queryByRole('menuitem', { name: newContract() })).toBeNull()

    expect(backend.calls.filter((call) => call.pathname.includes('/sales/'))).toEqual([])
  })

  it.each(WITHOUT_SALES)('a pasted ?tab=offersContracts opens the default tab and still calls no sales endpoint: %s', async (_why, signedIn) => {
    const backend = installDetail(signedIn)
    renderDetail('/contacts/c1?tab=offersContracts')

    expect(await screen.findByRole('button', { name: i18n.t('contactRowMenu.linkVehicle') })).toBeInTheDocument()
    await waitFor(() => expect(backend.callsTo(/\/contacts\/c1\/audit-log$/)).not.toHaveLength(0))
    expect(screen.queryByText(i18n.t('contactDetail.offersContracts.emptyState.title'))).toBeNull()
    expect(screen.getByRole('tab', { name: new RegExp(i18n.t('contactDetail.tabs.overview')) })).toHaveAttribute(
      'aria-selected',
      'true',
    )
    expect(backend.calls.filter((call) => call.pathname.includes('/sales/'))).toEqual([])
  })

  it('a Betrieb with sales still reads the deals and offers both actions', async () => {
    const user = userEvent.setup()
    const backend = installDetail(session(['sales']))
    renderDetail()

    expect(await screen.findByRole('tab', { name: new RegExp(offersTab()) })).toBeInTheDocument()
    expect(await screen.findByRole('button', { name: newOffer() })).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: i18n.t('common.moreActions') }))
    expect(await screen.findByRole('menuitem', { name: newContract() })).toBeInTheDocument()
    await waitFor(() => expect(backend.callsTo(/\/sales\/offers$/, 'GET')).not.toHaveLength(0))
    await waitFor(() => expect(backend.callsTo(/\/sales\/contracts$/, 'GET')).not.toHaveLength(0))
  })
})

// A module closed since the session was read: the API's 403 says so, not a failed load.
describe('Contact detail for a role that may not read sales (KAN-869)', () => {
  it('says the offers and contracts are not visible to the role, not that they failed to load', async () => {
    const user = userEvent.setup()
    const forbidden = vi.fn(() => status(403, { error: { code: 'forbidden', message: "Not permitted to read 'sales_offers'.", details: null } }))
    installFakeBackend([
      session(['sales', 'aftersales']),
      { match: /^\/contacts\/c1$/, handler: () => contact({ id: 'c1', contactNumber: 'K-1001', lastName: 'Aebi' }) },
      { match: /^\/contacts\/c1\/phones$/, handler: () => ({ items: [] }) },
      { match: /^\/contacts\/c1\/emails$/, handler: () => ({ items: [] }) },
      { match: /^\/contacts\/c1\/vehicles$/, handler: () => ({ items: [], nextCursor: null }) },
      { match: /^\/contacts\/c1\/external-ids$/, handler: () => ({ items: [], nextCursor: null }) },
      { match: /^\/contacts\/c1\/audit-log$/, handler: () => ({ items: [], nextCursor: null }) },
      { match: /^\/sales\/offers$/, handler: forbidden },
      { match: /^\/sales\/contracts$/, handler: forbidden },
    ])
    // The app's own client (api/queryClient.ts) retries a failed read three times with backoff; a
    // refusal is not retried (KAN-1084), so the sentence shows at once rather than after some seven seconds.
    const queryClient = createQueryClient()
    queryClient.setDefaultOptions({ queries: { ...queryClient.getDefaultOptions().queries, gcTime: 0 } })
    renderDetail('/contacts/c1', queryClient)

    await user.click(await screen.findByRole('tab', { name: new RegExp(offersTab()) }))
    expect(await screen.findByText(i18n.t('contactDetail.errors.offersContractsNotPermitted'))).toBeInTheDocument()
    expect(screen.queryByText(i18n.t('contactDetail.errors.failedToLoadOffersContracts'))).toBeNull()
    expect(forbidden).toHaveBeenCalledTimes(2) // offers and contracts, each asked once
  })
})

describe('Contact detail header (KAN-468; FR-22 amended, ADR-061)', () => {
  it('has no «Edit»: «New offer» is the primary, «Link vehicle» the alternative', async () => {
    const user = userEvent.setup()
    installDetail(session(['sales']))
    renderDetail()

    const primary = await screen.findByRole('button', { name: newOffer() })
    expect(primary).toHaveAttribute('data-variant', 'filled')
    expect(screen.getByRole('button', { name: i18n.t('contactRowMenu.linkVehicle') })).toHaveAttribute(
      'data-variant',
      'default',
    )
    expect(screen.queryByRole('button', { name: EDIT })).toBeNull()

    await user.click(screen.getByRole('button', { name: i18n.t('common.moreActions') }))
    expect(await screen.findByRole('menuitem', { name: new RegExp(i18n.t('contactRowMenu.mergeInto')) })).toBeInTheDocument()
    expect(screen.queryByRole('menuitem', { name: EDIT })).toBeNull()
  })
})

describe('Contacts list row menu without Verkauf (KAN-377, KAN-872)', () => {
  it.each(WITHOUT_SALES)('offers neither "New offer" nor "New contract": %s', async (_why, signedIn) => {
    const user = userEvent.setup()
    const backend = installFakeBackend([
      signedIn,
      { method: 'GET', match: /^\/contacts$/, handler: () => contactPage([contact({ id: 'c1', lastName: 'Aebi' })]) },
    ])
    renderWithProviders(<ContactsListPage />, { route: '/contacts' })

    const [menuButton] = await screen.findAllByRole('button', { name: i18n.t('common.rowActionsLabel') })
    await user.click(menuButton)
    // KAN-468: the list opens the record with «Open»; there is no «Edit».
    expect(await screen.findByRole('menuitem', { name: new RegExp(i18n.t('contactsList.rowActions.open')) })).toBeInTheDocument()
    expect(screen.queryByRole('menuitem', { name: EDIT })).toBeNull()
    expect(screen.queryByRole('menuitem', { name: newOffer() })).toBeNull()
    expect(screen.queryByRole('menuitem', { name: newContract() })).toBeNull()
    expect(backend.calls.filter((call) => call.pathname.includes('/sales/'))).toEqual([])
  })
})

describe('A role that may not write offers or contracts (KAN-884, ADR-104)', () => {
  // The technician or an aftersales user in a Betrieb with the sales module: every
  // capability but the two the server refuses them (KAN-869's matrix).
  const withoutDealWrites = ALL_GATED_CAPABILITIES.filter((c) => c !== 'sales_offers' && c !== 'sales_contracts')
  const restrictedSession: FakeRoute = {
    method: 'GET',
    match: /\/auth\/me$/,
    handler: () => ({
      user: { id: 'user-1', firstName: 'Test', lastName: 'User', email: 'test@example.ch', accessRoles: [] },
      activeDealership: { id: 'd-1', legalName: 'Garage Nord AG' },
      memberships: [{ id: 'd-1', legalName: 'Garage Nord AG' }],
      entitlements: ['sales', 'aftersales'],
      readableModules: readableModulesOf(['sales', 'aftersales']),
      writableCapabilities: withoutDealWrites,
    }),
  }

  it('is offered neither «Neue Offerte» nor «Neuer Vertrag» on the contact header, overflow or empty tab', async () => {
    const user = userEvent.setup()
    installFakeBackend([
      restrictedSession,
      { match: /^\/contacts\/c1$/, handler: () => contact({ id: 'c1', contactNumber: 'K-1001', lastName: 'Aebi' }) },
      { match: /^\/contacts\/c1\/phones$/, handler: () => ({ items: [] }) },
      { match: /^\/contacts\/c1\/emails$/, handler: () => ({ items: [] }) },
      { match: /^\/contacts\/c1\/vehicles$/, handler: () => ({ items: [], nextCursor: null }) },
      { match: /^\/contacts\/c1\/external-ids$/, handler: () => ({ items: [], nextCursor: null }) },
      { match: /^\/contacts\/c1\/audit-log$/, handler: () => ({ items: [], nextCursor: null }) },
      { match: /^\/sales\/offers$/, handler: () => ({ items: [], nextCursor: null }) },
      { match: /^\/sales\/contracts$/, handler: () => ({ items: [], nextCursor: null }) },
    ])
    renderDetail()

    // «Fahrzeug verknüpfen» becomes the primary, as without the sales module.
    expect(await screen.findByRole('button', { name: i18n.t('contactRowMenu.linkVehicle') })).toHaveAttribute(
      'data-variant',
      'filled',
    )
    expect(screen.queryByRole('button', { name: newOffer() })).toBeNull()
    await user.click(screen.getByRole('button', { name: i18n.t('common.moreActions') }))
    expect(await screen.findByRole('menuitem', { name: new RegExp(i18n.t('contactRowMenu.mergeInto')) })).toBeInTheDocument()
    expect(screen.queryByRole('menuitem', { name: newOffer() })).toBeNull()
    expect(screen.queryByRole('menuitem', { name: newContract() })).toBeNull()
    await user.keyboard('{Escape}')

    await user.click(screen.getByRole('tab', { name: new RegExp(offersTab()) }))
    expect(await screen.findByText(i18n.t('contactDetail.offersContracts.emptyState.title'))).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: i18n.t('salesList.newOffer') })).toBeNull()
    expect(screen.queryByRole('button', { name: newContract() })).toBeNull()
  })

  it('is offered neither in the contacts list row menu', async () => {
    const user = userEvent.setup()
    installFakeBackend([
      restrictedSession,
      { method: 'GET', match: /^\/contacts$/, handler: () => contactPage([contact({ id: 'c1', lastName: 'Aebi' })]) },
    ])
    renderWithProviders(<ContactsListPage />, { route: '/contacts' })

    const [menuButton] = await screen.findAllByRole('button', { name: i18n.t('common.rowActionsLabel') })
    await user.click(menuButton)
    expect(await screen.findByRole('menuitem', { name: new RegExp(i18n.t('contactsList.rowActions.open')) })).toBeInTheDocument()
    expect(screen.queryByRole('menuitem', { name: newOffer() })).toBeNull()
    expect(screen.queryByRole('menuitem', { name: newContract() })).toBeNull()
  })
})
