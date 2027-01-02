// @vitest-environment jsdom
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { afterEach, describe, expect, it } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import { MantineProvider } from '@mantine/core'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import i18n from '../../i18n'
import App from '../../App'
import type { ReadableModule } from '../../api/types'
import { MODULE_SCREENS } from '../../auth/moduleScreens'
import { testTheme } from '../../test/testTheme'
import { ALL_ENTITLEMENTS, ALL_GATED_CAPABILITIES, installFakeBackend, type FakeBackend } from '../../test/fakeBackend'

// KAN-872 (ADR-348) through the real route table of App.tsx: a module closed to the user's roles
// answers with one page that says so, asking the API nothing; the technician's phone stays open.

const APP_SOURCE = readFileSync(join(__dirname, '..', '..', 'App.tsx'), 'utf8')

const read = (module: ReadableModule['module'], unreadableCapabilities: string[] = []): ReadableModule => ({
  module, withPrices: true, unreadableCapabilities,
})
const TECHNICIAN = [read('contacts'), read('vehicles')]
const PARTS = [
  read('stock'), read('sales'), read('valuations'),
  read('workshop', ['planner', 'planner_resources', 'service_packages']),
  read('contacts'), read('vehicles'),
]

function signedIn(readableModules: ReadableModule[], entitlements: string[] = ALL_ENTITLEMENTS): FakeBackend {
  return installFakeBackend([
    {
      method: 'GET',
      match: /\/auth\/me$/,
      handler: () => ({
        user: {
          id: 'user-1', dealershipId: 'd-1', firstName: 'Tim', lastName: 'Meier', email: 'tim@example.ch',
          phone: null, role: 'technician', accessRoles: ['technician'], isDealerManager: false,
          employmentStatus: 'active', authIdentityId: 'auth-1', status: 'active', version: 1,
          createdAt: '2026-01-01T00:00:00Z', updatedAt: '2026-01-01T00:00:00Z',
        },
        activeDealership: { id: 'd-1', legalName: 'Garage Muster AG', status: 'active' },
        memberships: [{ id: 'd-1', legalName: 'Garage Muster AG' }],
        entitlements,
        writableCapabilities: ALL_GATED_CAPABILITIES,
        readableModules,
        isActiveDealershipManager: false,
      }),
    },
    { method: 'GET', match: /^\/dealerships\/d-1\/status$/, handler: () => ({ dealershipId: 'd-1', state: 'ok', attentionCount: 0, items: [] }) },
  ])
}

function renderApp(path: string) {
  window.history.replaceState(null, '', path)
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MantineProvider theme={testTheme} env="test" withCssVariables={false} withGlobalClasses={false}>
        <App />
      </MantineProvider>
    </QueryClientProvider>,
  )
}

afterEach(() => window.history.replaceState(null, '', '/'))

describe('App.tsx: every screen of a settable module sits under its reading guard (KAN-872)', () => {
  // An opening or self-closing <Route …>, or </Route>: the guard's block is found by depth.
  const ROUTE_TAG = /<Route\b(?:[^{}>]|\{(?:[^{}]|\{[^{}]*\})*\})*>|<\/Route>/g
  const guardedPaths = (screenPath: string): string[] => {
    const start = APP_SOURCE.indexOf(`<Route element={<RequireModuleRead screen="${screenPath}" />}>`)
    expect(start, screenPath).toBeGreaterThan(-1)
    let depth = 0
    for (const tag of APP_SOURCE.slice(start).matchAll(ROUTE_TAG)) {
      if (tag[0] === '</Route>') depth -= 1
      else if (!tag[0].endsWith('/>')) depth += 1
      if (depth === 0) {
        const block = APP_SOURCE.slice(start, start + tag.index)
        return [...block.matchAll(/path="(\/[^"]*)"/g)].map((m) => m[1])
      }
    }
    throw new Error(`the guard of ${screenPath} is never closed`)
  }

  it('guards exactly the addresses at and under each screen', () => {
    const all = [...APP_SOURCE.matchAll(/path="(\/[^"]*)"/g)].map((m) => m[1])
    for (const screenPath of Object.keys(MODULE_SCREENS)) {
      const own = all.filter((path) => path === screenPath || path.startsWith(`${screenPath}/`))
      expect(own.length, screenPath).toBeGreaterThan(0)
      expect(guardedPaths(screenPath), screenPath).toEqual(own)
    }
  })
})

describe('a module closed to the role (KAN-872)', () => {
  it.each([
    ['/stock', 'shell.nav.inventory', /^\/inventory\//],
    ['/stock/car-1?tab=wagenbuch', 'shell.nav.inventory', /^\/inventory\//],
    ['/sales/contracts/contract-1', 'shell.nav.sales', /^\/sales\//],
    ['/valuations/new', 'shell.nav.valuations', /^\/valuations/],
    ['/aftersales/orders/order-1', 'shell.nav.orders', /^\/(service-orders|dealerships\/d-1\/service-orders)/],
    ['/parts/articles', 'shell.nav.parts', /\/parts\//],
  ])('says so at %s and asks the API for nothing of it', async (path, labelKey, calls) => {
    const backend = signedIn(TECHNICIAN)
    renderApp(path)
    expect(await screen.findByTestId('module-refusal')).toBeInTheDocument()
    expect(
      screen.getByRole('heading', { level: 1, name: i18n.t('shell.moduleRefusal.title', { module: i18n.t(labelKey) }) }),
    ).toBeInTheDocument()
    expect(screen.getByRole('link', { name: i18n.t('shell.administrationRefusal.toDashboard') })).toHaveAttribute('href', '/')
    expect(backend.callsTo(calls)).toHaveLength(0)
  })

  it('refuses the planner to a role that reads only orders and parts of the workshop', async () => {
    signedIn(PARTS)
    renderApp('/planner')
    expect(await screen.findByTestId('module-refusal')).toBeInTheDocument()
    expect(window.location.pathname).toBe('/planner')
  })

  it('opens parts for that role', async () => {
    const backend = signedIn(PARTS)
    renderApp('/parts/articles')
    await waitFor(() => expect(backend.callsTo(/\/parts\/articles/).length).toBeGreaterThan(0), { timeout: 8000 })
    expect(screen.queryByTestId('module-refusal')).not.toBeInTheDocument()
  })

  it("never closes the technician's phone: his day opens without a right to read the workshop", async () => {
    signedIn(TECHNICIAN)
    renderApp('/workshop')
    expect(await screen.findByRole('heading', { level: 2, name: 'Meine Arbeiten heute' }, { timeout: 8000 })).toBeInTheDocument()
    expect(window.location.pathname).toBe('/workshop')
    expect(screen.queryByTestId('module-refusal')).not.toBeInTheDocument()
  })

  it('keeps the way out of a module the Betrieb does not hold: the entitlement guard answers first', async () => {
    signedIn([read('contacts'), read('vehicles')], ['aftersales'])
    renderApp('/stock')
    await waitFor(() => expect(window.location.pathname).not.toBe('/stock'))
    expect(screen.queryByTestId('module-refusal')).not.toBeInTheDocument()
  })
})
