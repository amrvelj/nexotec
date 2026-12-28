// @vitest-environment jsdom
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MantineProvider } from '@mantine/core'
import { QueryClientProvider } from '@tanstack/react-query'
import App from '../../App'
import i18n from '../../i18n'
import { createQueryClient } from '../../api/queryClient'
import { ALL_ENTITLEMENTS, ALL_GATED_CAPABILITIES, ALL_READABLE_MODULES, installFakeBackend } from '../../test/fakeBackend'
import { testTheme } from '../../test/testTheme'
import { isOfferedWhileOpen } from './addressesWhileOpen'

// KAN-1706: while a Nexotec employee has a customer's Betrieb open, an address of Nexotec's own tenant (`/contacts`
// typed, a bookmark) opened under that Betrieb's banner. It now says why it is not available here. The addresses are
// read from the real route table of App.tsx, so a new route is refused unless it is named here and in the guard.

const APP_SOURCE = readFileSync(join(__dirname, '..', '..', 'App.tsx'), 'utf8')
const CONSTANTS: Record<string, string> = { STATUS_PATH: '/status', LEGAL_TERMS_PATH: '/legal/terms', LEGAL_PRIVACY_PATH: '/legal/privacy' }
// An opening or self-closing <Route …> (an attribute may hold JSX in braces), or </Route>.
const ROUTE_TAG = /<Route\b(?:[^{}>]|\{(?:[^{}]|\{[^{}]*\})*\})*>|<\/Route>/g

interface TableRoute {
  path: string
  /** The shell it stands in; undefined: reachable without a session. */
  layout: 'desktop' | 'phone' | undefined
  /** It only sends the browser on. */
  movesOn: boolean
}

function routeTable(source: string): TableRoute[] {
  const routes: TableRoute[] = []
  const open: { path: string; layout: TableRoute['layout'] }[] = [{ path: '', layout: undefined }]
  for (const [tag] of source.matchAll(ROUTE_TAG)) {
    if (tag === '</Route>') {
      open.pop()
      continue
    }
    const parent = open[open.length - 1]
    const own = /\spath="([^"]*)"/.exec(tag)?.[1] ?? CONSTANTS[/\spath=\{(\w+)\}/.exec(tag)?.[1] ?? '']
    if (own === undefined && /\spath=/.test(tag)) throw new Error(`a path this test cannot read: ${tag}`)
    const path = own === undefined ? parent.path : own.startsWith('/') || own === '*' ? own : `${parent.path}/${own}`
    const layout = tag.includes('<ProtectedLayout />') ? 'desktop' : tag.includes('<PhoneLayout />') ? 'phone' : parent.layout
    if (own !== undefined || /\sindex\b/.test(tag)) routes.push({ path, layout, movesOn: /<(?:MovedAddress|Navigate|\w*Redirect|SettingsAreaAddress)\b/.test(tag) })
    if (!tag.endsWith('/>')) open.push({ path, layout })
  }
  expect(open).toHaveLength(1)
  return routes
}

const TABLE = routeTable(APP_SOURCE)
const SIGNED_IN = [...new Set(TABLE.filter((route) => route.layout).map((route) => route.path))]

/** What stays open beside a Betrieb: its Verwaltung, «Nexotec», the person's own pages and the status page. */
const OFFERED = [
  /^\/administration\/(?!legal-acceptance$)/,
  /^\/platform\//,
  /^\/account(\/|$)/,
  /^\/notifications$/, // his own inbox: the bell stands in the shell all the while
  /^\/status$/,
  // Where a provider sends the browser back to a Verwaltung or an account page.
  /^\/(mail-link|business-profile-link)\/callback$/,
  // Old addresses of «Nexotec»: they only lead there.
  /^\/settings\/reference$/,
  /^\/integrations$/,
]
const offered = (path: string) => OFFERED.some((pattern) => pattern.test(path))
const address = (path: string) => path.replace(/:\w+/g, '019aa000-0000-7000-8000-000000000001')

const NEXOTEC = { id: 'nexotec', legalName: 'Nexotec AG', status: 'active' }
const CONTACTS_TITLE = () => i18n.t('contactsList.title')

function openBetrieb(path: string, own: { modules: string[]; manager: boolean } = { modules: ALL_ENTITLEMENTS, manager: false }) {
  sessionStorage.setItem('nexotec.commissioning', JSON.stringify({ id: 'sued', name: 'Garage Süd', userId: 'petra' }))
  const backend = installFakeBackend([
    {
      method: 'GET',
      match: /^\/auth\/me$/,
      handler: () => ({
        user: {
          id: 'petra', dealershipId: 'nexotec', firstName: 'Petra', lastName: 'Support', email: 'petra@example.ch', phone: null, role: 'admin',
          accessRoles: ['platform_admin'], isDealerManager: false, employmentStatus: 'active', authIdentityId: 'a', status: 'active', version: 1,
          createdAt: '2026-12-01T09:00:00Z', updatedAt: '2026-12-01T09:00:00Z',
        },
        activeDealership: NEXOTEC,
        memberships: [NEXOTEC],
        entitlements: own.modules,
        readableModules: ALL_READABLE_MODULES,
        writableCapabilities: ALL_GATED_CAPABILITIES,
        isActiveDealershipManager: own.manager,
      }),
    },
    { method: 'GET', match: /^\/dealerships\/sued$/, handler: () => ({ id: 'sued', legalName: 'Garage Süd AG', tradeName: 'Garage Süd', status: 'active', version: 1 }) },
    { method: 'GET', match: /^\/dealerships\/sued\/entitlements$/, handler: () => ({ modules: ['sales'], entitlementsVersion: 1, dealershipVersion: 1 }) },
    { method: 'GET', match: /^\/dealerships\/nexotec\/status$/, handler: () => ({ dealershipId: 'nexotec', state: 'ok', attentionCount: 0, items: [] }) },
  ])
  window.history.replaceState(null, '', path)
  render(
    <QueryClientProvider client={createQueryClient()}>
      <MantineProvider theme={testTheme} env="test" withCssVariables={false} withGlobalClasses={false}>
        <App />
      </MantineProvider>
    </QueryClientProvider>,
  )
  return backend
}

/** Every address the app goes to from here on, other than the one it stands on. */
function addressesVisited() {
  const start = window.location.pathname
  const push = vi.spyOn(window.history, 'pushState')
  const replace = vi.spyOn(window.history, 'replaceState')
  return () =>
    [...push.mock.calls, ...replace.mock.calls].map(([, , url]) => new URL(String(url), window.location.origin).pathname).filter((path) => path !== start)
}

const refusal = () => screen.findByTestId('commissioning-refusal')

beforeEach(() => sessionStorage.clear())
afterEach(() => {
  vi.restoreAllMocks()
  sessionStorage.clear()
  window.history.replaceState(null, '', '/')
})

describe('the route table while a customer’s Betrieb is open (KAN-1706)', () => {
  it('is read whole: the screens of both shells, and by name what needs no session', () => {
    expect(SIGNED_IN.length).toBeGreaterThan(70)
    for (const path of ['/', '/contacts/:id', '/parts/articles', '/administration/business/locations/:locationId', '/workshop/jobs/:jobId']) {
      expect(SIGNED_IN).toContain(path)
    }
    expect(TABLE.filter((route) => !route.layout).map((route) => route.path)).toEqual([
      '/login', '/password-reset', '/password-reset/confirm', '/invitations/accept', '/d', '/legal/terms', '/legal/privacy',
      '/handover-trial', // asks for the session itself, and opens without one where there is no reception (KAN-1777)
      '*',
    ])
  })

  it.each(SIGNED_IN)('%s is offered or refused as ruled', (path) => {
    expect(isOfferedWhileOpen(address(path))).toBe(offered(path))
  })

  it.each(SIGNED_IN.filter((path) => !offered(path)))('%s says why it is not available here, and asks for nothing', async (path) => {
    const backend = openBetrieb(address(path))
    const page = within(await refusal())
    expect(page.getByRole('heading', { level: 1, name: i18n.t('shell.commissioning.notHere.title') })).toBeInTheDocument()
    expect(page.getByText(/Garage Süd/)).toBeInTheDocument()
    expect(page.getByRole('button', { name: i18n.t('shell.commissioning.end') })).toBeInTheDocument()
    expect(page.getByRole('link', { name: i18n.t('shell.commissioning.notHere.toAdministration') })).toHaveAttribute('href', '/administration/business')
    // The banner stands over it in the phone's shell as in the desk's.
    expect(screen.getByText(i18n.t('shell.commissioning.banner', { name: 'Garage Süd' }))).toBeInTheDocument()
    expect(window.location.pathname).toBe(address(path))
    // Nothing of Nexotec's own tenant is read, nor noted as opened.
    const session = /^\/(auth|me|dealerships\/(sued|nexotec)(\/(entitlements|status))?$)/
    expect(backend.calls.map((call) => call.pathname).filter((called) => !session.test(called) || called.includes('recent:'))).toEqual([])
  })
})

describe('from the refusal onwards (KAN-1706)', () => {
  // Two buttons of that name stand on the page: its own and the banner's. Both do what its text says.
  it.each([['the page', 1], ['the banner', 0]])('«Beenden» of %s opens the same address as before', async (_of, which) => {
    const backend = openBetrieb('/contacts?q=muster')
    await refusal()
    const ends = screen.getAllByRole('button', { name: i18n.t('shell.commissioning.end') })
    expect(ends).toHaveLength(2)
    const visited = addressesVisited()
    await userEvent.click(ends[which])

    expect(await screen.findByRole('heading', { level: 1, name: CONTACTS_TITLE() })).toBeInTheDocument()
    expect(window.location.pathname + window.location.search).toBe('/contacts?q=muster')
    expect(visited()).toEqual([])
    expect(screen.queryByTestId('commissioning-refusal')).not.toBeInTheDocument()
    expect(screen.queryByText(i18n.t('shell.commissioning.banner', { name: 'Garage Süd' }))).not.toBeInTheDocument()
    expect(sessionStorage.getItem('nexotec.commissioning')).toBeNull()
    // D-A-52: no token, no switch into the Betrieb.
    expect(backend.calls.filter((call) => call.pathname.startsWith('/auth/') && call.method !== 'GET')).toEqual([])
  })

  // The list is the banner's way out everywhere else. Until it stood, the page left was drawn once more as Nexotec's
  // own — here a tab Nexotec's Betrieb has no module for, which leads to the dashboard (KAN-1655) and got there last.
  it('the banner’s «Beenden» leads from a Verwaltung page to the list, and nowhere else', async () => {
    openBetrieb('/administration/sales/publishing', { modules: ['vehicles', 'inventory'], manager: true })
    await screen.findByRole('heading', { level: 1, name: i18n.t('shell.nav.sales') })
    const visited = addressesVisited()
    await userEvent.click(screen.getByRole('button', { name: i18n.t('shell.commissioning.end') }))
    expect(await screen.findByRole('heading', { level: 1, name: i18n.t('shell.nav.dealerships') })).toBeInTheDocument()
    expect(visited()).toEqual(['/platform/dealerships/all'])
  })

  it('the link leads back to the Betrieb’s Verwaltung', async () => {
    openBetrieb('/stock')
    await userEvent.click(within(await refusal()).getByRole('link', { name: i18n.t('shell.commissioning.notHere.toAdministration') }))
    await waitFor(() => expect(window.location.pathname).toBe('/administration/business/company'))
    expect(screen.queryByTestId('commissioning-refusal')).not.toBeInTheDocument()
  })

  it.each([['/administration/advanced', 'shell.nav.advanced'], ['/status', 'shell.nav.status']])('%s stays open', async (path, titleKey) => {
    openBetrieb(path)
    expect(await screen.findByRole('heading', { level: 1, name: i18n.t(titleKey) })).toBeInTheDocument()
    expect(screen.queryByTestId('commissioning-refusal')).not.toBeInTheDocument()
  })

  it('the breadcrumb offers no way to the dashboard, which is Nexotec’s own', async () => {
    openBetrieb('/administration/advanced')
    await screen.findByRole('heading', { level: 1, name: i18n.t('shell.nav.advanced') })
    expect(screen.queryByRole('link', { name: i18n.t('shell.nav.dashboard') })).not.toBeInTheDocument()
  })
})
