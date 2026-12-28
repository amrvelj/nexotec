// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Route, Routes, useLocation } from 'react-router-dom'
import i18n from '../../i18n'
import { api } from '../../api/client'
import { createQueryClient } from '../../api/queryClient'
import { useAuth } from '../../auth/AuthContext'
import { RequireBetriebsAdmin } from '../routes/RequireBetriebsAdmin'
import { DmsShell } from '../../layout/DmsShell'
import { AllDealershipsPage } from '../../modules/admin/pages/AllDealershipsPage'
import { ALL_ENTITLEMENTS, ALL_GATED_CAPABILITIES, ALL_READABLE_MODULES, installFakeBackend, status, type FakeRoute } from '../../test/fakeBackend'
import { renderWithProviders } from '../../test/renderWithProviders'
import { useAdministeredDealership } from '../useAdministeredDealership'

// KAN-914 criteria 13 and 14 (D-A-47, D-A-52): a Nexotec employee opens a customer's Verwaltung from
// «Alle Betriebe» — its menus and nothing else of the Betrieb, under a banner that stays until «Beenden».
// No token is minted and nobody is switched: the choice is the screen's.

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

const NOW = '2026-12-01T09:00:00Z'
const STORAGE_KEY = 'nexotec.commissioning'

const betrieb = (id: string, tradeName: string, state = 'pending_onboarding') => ({
  id, legalName: `${tradeName} AG`, tradeName, status: state, uid: null, createdAt: NOW, version: 1,
  address: { street: 'Weg', houseNumber: '1', postalCode: '3000', locality: 'Bern', canton: 'BE', country: 'CH' },
})
const NORD = betrieb('nord', 'Garage Nord')
const SUED = betrieb('sued', 'Garage Süd', 'active')
const ALT = betrieb('alt', 'Garage Alt', 'offboarded')
const MODULES: Record<string, string[]> = { nord: ['sales'], sued: ['sales', 'aftersales'] }

function session(who: 'staff' | 'betriebsAdmin', userId = 'petra'): FakeRoute {
  const staff = who === 'staff'
  const own = staff ? { id: 'nexotec', legalName: 'Nexotec AG', status: 'active' } : { id: 'west', legalName: 'Garage West AG', status: 'active' }
  return {
    method: 'GET',
    match: /\/auth\/me$/,
    handler: () => ({
      user: {
        id: userId, dealershipId: own.id, firstName: 'Petra', lastName: 'Support', email: 'petra@example.ch', phone: null,
        role: 'admin', accessRoles: [staff ? 'platform_admin' : 'sales'], isDealerManager: !staff, employmentStatus: 'active',
        authIdentityId: 'a', status: 'active', version: 1, createdAt: NOW, updatedAt: NOW,
      },
      activeDealership: own,
      memberships: [own],
      entitlements: staff ? [] : ALL_ENTITLEMENTS,
      readableModules: ALL_READABLE_MODULES,
      writableCapabilities: ALL_GATED_CAPABILITIES,
      isActiveDealershipManager: !staff,
    }),
  }
}

const routes = (who: 'staff' | 'betriebsAdmin' = 'staff'): FakeRoute[] => [
  session(who),
  { method: 'GET', match: /^\/dealerships$/, handler: () => ({ items: [NORD, SUED, ALT], nextCursor: null }) },
  { method: 'GET', match: /^\/dealerships\/(nord|sued)$/, handler: (req) => (req.pathname.endsWith('nord') ? NORD : SUED) },
  { method: 'GET', match: /^\/dealerships\/[^/]+\/entitlements$/, handler: (req) => ({ modules: MODULES[req.pathname.split('/')[2]], entitlementsVersion: 1, dealershipVersion: 1 }) },
  // A read whose key names no Betrieb, as several screens have: it answers for the Betrieb in its path.
  { method: 'GET', match: /^\/dealerships\/[^/]+\/probe$/, handler: (req) => ({ of: req.pathname.split('/')[2] }) },
]

/** Stands in for a Verwaltung screen. */
function AdministrationProbe() {
  const { dealershipId, entitlements, activated, byStaff, needsReason, ready } = useAdministeredDealership()
  const { activeDealership } = useAuth()
  const queryClient = useQueryClient()
  const save = async () => queryClient.setQueryData(['probe'], await api.put<{ of: string }>(`/dealerships/${dealershipId}/probe`, {}))
  const probe = useQuery({ queryKey: ['probe'], queryFn: () => api.get<{ of: string }>(`/dealerships/${dealershipId}/probe`), enabled: ready })
  return (
    <div>
      <div data-testid="administered">{JSON.stringify({ dealershipId, entitlements, activated, byStaff, needsReason })}</div>
      <div data-testid="signed-in-to">{activeDealership?.id}</div>
      <div data-testid="probe">{probe.data?.of ?? '…'}</div>
      <button onClick={() => void save()}>save the probe</button>
    </div>
  )
}

function Path() {
  return <div data-testid="path">{useLocation().pathname}</div>
}

function renderApp(backendRoutes: FakeRoute[], route = '/platform/dealerships/all') {
  Object.defineProperty(window, 'innerWidth', { configurable: true, writable: true, value: 1920 })
  const backend = installFakeBackend(backendRoutes)
  renderWithProviders(
    <DmsShell>
      <Path />
      <Routes>
        <Route path="/platform/dealerships/all" element={<AllDealershipsPage />} />
        <Route element={<RequireBetriebsAdmin />}>
          <Route path="/administration/*" element={<AdministrationProbe />} />
        </Route>
      </Routes>
    </DmsShell>,
    // The app's own client: its cache outlives a screen, as a customer's answers must not.
    { route, queryClient: createQueryClient() },
  )
  return backend
}

const administered = async () => JSON.parse((await screen.findByTestId('administered')).textContent!) as Record<string, unknown>
const nav = () => screen.findByRole('navigation', { name: i18n.t('shell.sidebar.mainNavigation') })
const hrefs = async () => within(await nav()).getAllByRole('link', { hidden: true }).map((link) => link.getAttribute('href'))
const banner = (name: string) => i18n.t('shell.commissioning.banner', { name })

const openFromRow = async (name: string) => userEvent.click(await screen.findByText(name))

beforeEach(() => sessionStorage.clear())
afterEach(() => {
  sessionStorage.clear()
  localStorage.clear()
})

describe('«Verwaltung öffnen» (KAN-914 criterion 13)', () => {
  it("shows that Betrieb's Verwaltung and nothing else of it, under a banner that cannot be closed", async () => {
    const backend = renderApp(routes())
    await openFromRow('Garage Süd')

    expect(await administered()).toEqual({ dealershipId: 'sued', entitlements: ['sales', 'aftersales'], activated: true, byStaff: true, needsReason: true })
    expect(screen.getByTestId('path')).toHaveTextContent('/administration/business')
    const links = await hrefs()
    expect(links.filter((href) => href?.startsWith('/administration/'))).toEqual([
      '/administration/business', '/administration/sales', '/administration/workshop', '/administration/advanced',
    ])
    for (const href of ['/contacts', '/vehicles', '/sales', '/stock', '/aftersales', '/planner']) expect(links).not.toContain(href)
    expect(screen.queryByRole('button', { name: i18n.t('shell.newMenu.button') })).not.toBeInTheDocument()

    const notice = screen.getByRole('status')
    expect(notice).toHaveTextContent(banner('Garage Süd'))
    expect(within(notice).getAllByRole('button').map((b) => b.textContent)).toEqual([i18n.t('shell.commissioning.end')])
    // His session stays his own: no token, no switch, no support session.
    expect(screen.getByTestId('signed-in-to')).toHaveTextContent('nexotec')
    expect(backend.calls.filter((call) => call.method === 'POST')).toEqual([])
  })

  it('opens from the row menu too', async () => {
    renderApp(routes())
    const row = (await screen.findByText('Garage Nord')).closest('[role="row"]') as HTMLElement
    await userEvent.click(within(row).getByRole('button', { name: i18n.t('common.rowActionsLabel') }))
    await userEvent.click(await screen.findByRole('menuitem', { name: i18n.t('allDealerships.open') }))
    expect(await administered()).toMatchObject({ dealershipId: 'nord' })
  })

  it('leaves out a menu whose modules that Betrieb does not have, and asks no reason before activation', async () => {
    renderApp(routes())
    await openFromRow('Garage Nord')
    expect(await administered()).toMatchObject({ dealershipId: 'nord', entitlements: ['sales'], activated: false, needsReason: false })
    await waitFor(async () => expect(await hrefs()).not.toContain('/administration/workshop'))
    expect(await hrefs()).toContain('/administration/sales')
  })

  it('offers «+ Neu», his own tenant\'s, only while no Betrieb is open', async () => {
    renderApp(routes())
    expect(await screen.findByRole('button', { name: i18n.t('shell.newMenu.button') })).toBeInTheDocument()
  })

  it('«Beenden» leads back to the list, and Verwaltung is his own tenant again', async () => {
    renderApp(routes())
    await openFromRow('Garage Süd')
    await administered()
    await userEvent.click(screen.getByRole('button', { name: i18n.t('shell.commissioning.end') }))
    await waitFor(() => expect(screen.queryByText(banner('Garage Süd'))).not.toBeInTheDocument())
    expect(screen.getByTestId('path')).toHaveTextContent('/platform/dealerships/all')
    expect(sessionStorage.getItem(STORAGE_KEY)).toBeNull()
    expect(await hrefs()).toContain('/contacts')
  })

  it('a save of the last Betrieb that answers after another was opened writes nothing into its screens (KAN-1645)', async () => {
    let answer = () => {}
    const waits = new Promise<void>((resolve) => { answer = resolve })
    const backend = renderApp([
      ...routes(),
      { method: 'PUT', match: /\/probe$/, handler: async (req) => { await waits; return { of: `saved for ${req.pathname.split('/')[2]}` } } },
    ])
    await openFromRow('Garage Süd')
    await userEvent.click(await screen.findByRole('button', { name: 'save the probe' }))
    await waitFor(() => expect(backend.callsTo(/\/probe$/, 'PUT')).toHaveLength(1))
    await userEvent.click(screen.getByRole('button', { name: i18n.t('shell.commissioning.end') }))
    await openFromRow('Garage Nord')
    await waitFor(() => expect(screen.getByTestId('probe')).toHaveTextContent('nord'))

    answer()
    await act(() => new Promise<void>((resolve) => { setTimeout(resolve, 30) }))
    expect(screen.getByTestId('probe')).toHaveTextContent(/^nord$/)
  })

  it('shows nothing of the last Betrieb after another was opened', async () => {
    renderApp(routes())
    await openFromRow('Garage Süd')
    await waitFor(() => expect(screen.getByTestId('probe')).toHaveTextContent('sued'))
    await userEvent.click(screen.getByRole('button', { name: i18n.t('shell.commissioning.end') }))
    await openFromRow('Garage Nord')
    expect(await screen.findByTestId('probe')).not.toHaveTextContent('sued')
    await waitFor(() => expect(screen.getByTestId('probe')).toHaveTextContent('nord'))
  })

  it('a Betrieb that has ended is not opened, and its row says why', async () => {
    renderApp(routes())
    await openFromRow('Garage Alt')
    expect(screen.getByTestId('path')).toHaveTextContent('/platform/dealerships/all')
    const row = (await screen.findByText('Garage Alt')).closest('[role="row"]') as HTMLElement
    await userEvent.click(within(row).getByRole('button', { name: i18n.t('common.rowActionsLabel') }))
    expect(await screen.findByText(i18n.t('allDealerships.offboarded'))).toBeInTheDocument()
  })
})

describe('whose the choice is', () => {
  const stored = (userId: string) => sessionStorage.setItem(STORAGE_KEY, JSON.stringify({ id: 'sued', name: 'Garage Süd', userId }))

  it('lasts over a reload of the page', async () => {
    stored('petra')
    renderApp(routes(), '/administration/business')
    expect(await administered()).toMatchObject({ dealershipId: 'sued' })
    expect(screen.getByRole('status')).toHaveTextContent(banner('Garage Süd'))
  })

  it("is never another user's, and never a dealer's", async () => {
    stored('someone-else')
    renderApp(routes(), '/administration/business')
    expect(await administered()).toMatchObject({ dealershipId: 'nexotec', byStaff: true })
    await waitFor(() => expect(sessionStorage.getItem(STORAGE_KEY)).toBeNull())
  })

  it("a dealer administers his active Betrieb, and is never asked for Nexotec's reason", async () => {
    stored('petra')
    renderApp(routes('betriebsAdmin'), '/administration/business')
    expect(await administered()).toEqual({ dealershipId: 'west', entitlements: ALL_ENTITLEMENTS, activated: true, byStaff: false, needsReason: false })
    expect(screen.queryByRole('status')).not.toBeInTheDocument()
  })

  it('says so when the Betrieb cannot be read, and asks again', async () => {
    let answers = false
    stored('petra')
    renderApp(
      [
        session('staff'),
        { method: 'GET', match: /^\/dealerships\/sued$/, handler: () => (answers ? SUED : status(500, { error: { code: 'internal', message: 'boom' } })) },
        ...routes(),
      ],
      '/administration/business',
    )
    expect(await screen.findByText(i18n.t('shell.commissioning.loadError', { name: 'Garage Süd' }))).toBeInTheDocument()
    expect(screen.queryByTestId('administered')).not.toBeInTheDocument()
    answers = true
    await userEvent.click(screen.getByRole('button', { name: i18n.t('common.retry') }))
    expect(await administered()).toMatchObject({ dealershipId: 'sued' })
  })
})
