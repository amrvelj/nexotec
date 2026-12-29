// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Route, Routes, useLocation } from 'react-router-dom'
import { useAuth } from '../../auth/AuthContext'
import { AdministrationMenuLayout } from '../../modules/admin/pages/administration/AdministrationMenuLayout'
import { AdvancedSectionLayout } from '../../modules/admin/pages/administration/AdvancedSectionLayout'
import { installFakeBackend, type FakeRoute } from '../../test/fakeBackend'
import { renderWithProviders } from '../../test/renderWithProviders'
import { ADMINISTRATION_MENUS, administrationTabPath, ADVANCED_MENU, ADVANCED_SECTIONS, advancedSectionPath } from '../administrationMenus'
import { MovedAddress } from './MovedAddress'
import { RequireBetriebsAdmin } from './RequireBetriebsAdmin'

// KAN-1655: a page of «Verwaltung» that belongs to a module goes to the dashboard in a Betrieb without that module, as
// the module's own pages do (`RequireEntitlement`): the sidebar never offered it, but a switch, a bookmark or a stored
// link did, and each request then came back as «not found». Every tab and section that names a module is walked here, so
// a new one is covered; the guard, the layouts and the redirect are the app's own, `App.tsx` holds them to the same
// table (`architecture/administration-menu-routes.test.ts`).

const PAGES = [
  ...ADMINISTRATION_MENUS.flatMap((menu) =>
    menu.tabs.flatMap((tab) => (tab.module ? [[administrationTabPath(menu, tab), tab.module] as const] : [])),
  ),
  ...ADVANCED_SECTIONS.flatMap((section) => (section.module ? [[advancedSectionPath(section), section.module] as const] : [])),
]
/** Every module but this one. */
const without = (module: string) => ['sales', 'aftersales', 'parts', 'finance', 'reporting'].filter((each) => each !== module)
const NOW = '2026-12-01T09:00:00Z'

interface Server { active: 'nord' | 'sued'; modules: Record<'nord' | 'sued', string[]>; staff?: boolean; hold?: Promise<void> }

function session(server: Server) {
  const betriebe = { nord: { id: 'nord', legalName: 'Garage Nord AG', status: 'active' }, sued: { id: 'sued', legalName: 'Garage Süd AG', status: 'active' } }
  return {
    user: {
      id: 'petra', dealershipId: 'nord', firstName: 'Petra', lastName: 'Chef', email: 'petra@example.ch', phone: null, role: 'gm',
      accessRoles: [server.staff ? 'platform_admin' : 'sales'], isDealerManager: true, employmentStatus: 'active', authIdentityId: 'a',
      status: 'active', version: 1, createdAt: NOW, updatedAt: NOW,
    },
    activeDealership: betriebe[server.active],
    memberships: Object.values(betriebe),
    entitlements: server.modules[server.active],
    isActiveDealershipManager: true,
  }
}

function Controls() {
  const { user, switchDealership } = useAuth()
  const { pathname } = useLocation()
  return (
    <>
      <output aria-label="address">{pathname}</output>
      <output aria-label="user">{user?.id}</output>
      <button onClick={() => void switchDealership('sued')}>to Süd</button>
    </>
  )
}

function open(route: string, server: Server, more: FakeRoute[] = []) {
  installFakeBackend([
    ...more,
    { method: 'GET', match: /^\/auth\/me$/, handler: async () => { await server.hold; return session(server) } },
    { method: 'POST', match: /^\/auth\/switch-dealership$/, handler: () => { server.active = 'sued'; return session(server) } },
  ])
  renderWithProviders(
    <>
      <Controls />
      <Routes>
        <Route path="/" element={<p>the dashboard</p>} />
        <Route element={<RequireBetriebsAdmin />}>
          {ADMINISTRATION_MENUS.map((menu) => (
            <Route key={menu.id} path={menu.path} element={<AdministrationMenuLayout />}>
              <Route index element={<MovedAddress to={administrationTabPath(menu, menu.tabs[0])} />} />
              <Route path="*" element={<p>the page</p>} />
            </Route>
          ))}
          <Route path={ADVANCED_MENU.path} element={<AdvancedSectionLayout />}>
            <Route path="*" element={<p>the page</p>} />
          </Route>
        </Route>
      </Routes>
    </>,
    { route },
  )
}

const address = () => screen.getByRole('status', { name: 'address' }).textContent
const user = userEvent.setup()

beforeEach(() => sessionStorage.clear())
afterEach(() => sessionStorage.clear())

it('walks the three tabs of «Verkauf», the five of «Werkstatt» and the section «Grundwerte»', () => {
  expect(PAGES.map(([path]) => path)).toEqual([
    '/administration/sales/publishing',
    '/administration/sales/stock', // KAN-1628: «Bestand», licensed with `sales` like Stock
    '/administration/sales/valuations', // KAN-1435: «Bewertungen», licensed with `sales` like valuations
    ...['labour-rates', 'service-catalogue', 'planner-resources', 'article-groups', 'parts'].map((tab) => `/administration/workshop/${tab}`),
    '/administration/advanced/base-values',
  ])
})

describe.each(PAGES)('%s, a page of the module %s', (path, module) => {
  it.each(['', '/', '/beneath'])('from a bookmark (…%s) in a Betrieb without it: the dashboard', async (rest) => {
    open(`${path}${rest}`, { active: 'nord', modules: { nord: without(module), sued: [] } })
    expect(await screen.findByText('the dashboard')).toBeInTheDocument()
    expect(address()).toBe('/')
  })

  it('after a switch to a Betrieb without it: the dashboard', async () => {
    open(path, { active: 'nord', modules: { nord: [module], sued: without(module) } })
    expect(await screen.findByText('the page')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'to Süd' }))

    expect(await screen.findByText('the dashboard')).toBeInTheDocument()
    expect(address()).toBe('/')
  })

  it('while the session is being restored nothing is decided', async () => {
    let answer = () => {}
    open(path, { active: 'nord', modules: { nord: [module], sued: [] }, hold: new Promise((resolve) => { answer = resolve }) })
    await new Promise((resolve) => setTimeout(resolve, 20))
    expect(address()).toBe(path)
    expect(screen.queryByText('the dashboard')).toBeNull()

    answer()
    expect(await screen.findByText('the page')).toBeInTheDocument()
    expect(address()).toBe(path)
  })
})

it('a menu whose only tab needs the module leads to the dashboard from its own address too', async () => {
  open('/administration/sales', { active: 'nord', modules: { nord: without('sales'), sued: [] } })
  expect(await screen.findByText('the dashboard')).toBeInTheDocument()
})

describe('with a Betrieb Nexotec has open (KAN-914)', () => {
  const read = (id: string, modules: string[]): FakeRoute[] => [
    { method: 'GET', match: new RegExp(`^/dealerships/${id}$`), handler: () => ({ id, legalName: 'Garage West AG', tradeName: 'Garage West', status: 'pending_onboarding', version: 1 }) },
    { method: 'GET', match: new RegExp(`^/dealerships/${id}/entitlements$`), handler: () => ({ modules, entitlementsVersion: 1, dealershipVersion: 1 }) },
  ]
  const opened = () => sessionStorage.setItem('nexotec.commissioning', JSON.stringify({ id: 'west', name: 'Garage West', userId: 'petra' }))

  it("its modules decide, not staff's own", async () => {
    opened()
    open('/administration/sales/publishing', { active: 'nord', modules: { nord: [], sued: [] }, staff: true }, read('west', ['sales']))
    expect(await screen.findByText('the page')).toBeInTheDocument()
    expect(address()).toBe('/administration/sales/publishing')
  })

  it("without the module: the Betrieb's Verwaltung, for its dashboard is not theirs to see", async () => {
    opened()
    open('/administration/sales/publishing', { active: 'nord', modules: { nord: ['sales'], sued: [] }, staff: true }, read('west', ['aftersales']))
    await waitFor(() => expect(address()).toBe('/administration/business/company'))
  })
})
