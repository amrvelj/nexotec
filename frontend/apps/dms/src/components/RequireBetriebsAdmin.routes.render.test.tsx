// @vitest-environment jsdom
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { afterEach, describe, expect, it } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import { MantineProvider } from '@mantine/core'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import i18n from '../i18n'
import App from '../App'
import { testTheme } from '../test/testTheme'
import { ALL_ENTITLEMENTS, ALL_GATED_CAPABILITIES, installFakeBackend } from '../test/fakeBackend'

// KAN-910 PR-1 (review finding 4): the guard and the moved address through the
// real route table of App.tsx, not a table the test declares itself — so
// taking a route out from under the guard, or dropping the redirect, fails here.

/** The «Verwaltung» addresses that stay outside the guard, and why. */
const OUTSIDE_THE_GUARD = new Set([
  '/administration/legal-acceptance', // every user accepts the terms (ADR-108)
  '/administration/account-recovery', // staff's screen, in the «Nexotec» group
  '/administration/status', // the moved address, a redirect to /status
])

const APP_SOURCE = readFileSync(join(__dirname, '..', 'App.tsx'), 'utf8')

/** The tabs of Verwaltung › Werkstatt (KAN-963, ADR-266): children of the layout route
 *  `/administration/workshop`, so their paths are relative to it. */
const WORKSHOP_TABS = ['labour-rates', 'service-catalogue', 'planner-resources', 'article-groups', 'parts']

// An opening or self-closing <Route …> (an attribute may hold JSX in braces), or </Route>.
const ROUTE_TAG = /<Route\b(?:[^{}>]|\{(?:[^{}]|\{[^{}]*\})*\})*>|<\/Route>/g

/** The guard's route with everything inside it, up to its own closing tag — found by depth,
 *  not by the first `</Route>`: a layout route nests inside the guard (KAN-963). */
function guardedBlock(): string {
  const start = APP_SOURCE.indexOf('<Route element={<RequireBetriebsAdmin />}>')
  expect(start).toBeGreaterThan(-1)
  let depth = 0
  for (const tag of APP_SOURCE.slice(start).matchAll(ROUTE_TAG)) {
    if (tag[0] === '</Route>') depth -= 1
    else if (!tag[0].endsWith('/>')) depth += 1
    if (depth === 0) return APP_SOURCE.slice(start, start + tag.index + tag[0].length)
  }
  throw new Error('the guard route is never closed in App.tsx')
}

const administrationPaths = (source: string) => [...source.matchAll(/path="(\/administration\/[^"]*)"/g)].map((m) => m[1])

describe('App.tsx: every Verwaltung address sits under RequireBetriebsAdmin (KAN-910 criterion 9)', () => {
  it('guards the twenty-two dealer addresses and nothing else', () => {
    const guarded = administrationPaths(guardedBlock())
    // KAN-910's twenty-one — three of them (labour rates, planner resources, service catalogue)
    // now addresses that redirect into the menu «Werkstatt» — and the menu's own layout route
    // `/administration/workshop` (KAN-963, ruling 197).
    expect(guarded).toHaveLength(22)
    expect(guarded).toContain('/administration/workshop')
    expect(guarded.filter((path) => OUTSIDE_THE_GUARD.has(path))).toEqual([])
    // Every other route of the block is an /administration/ address too — the Werkstatt
    // layout's tabs, relative to it, are the only other paths: no module screen is refused
    // by accident.
    const paths = [...guardedBlock().matchAll(/path="([^"]*)"/g)].map((m) => m[1])
    expect(paths.filter((path) => !path.startsWith('/administration/'))).toEqual(WORKSHOP_TABS)
    expect(paths.filter((path) => path.startsWith('/administration/'))).toEqual(guarded)
  })

  it('leaves outside the guard only the addresses that are not the Betriebs-Admin\'s', () => {
    const guarded = new Set(administrationPaths(guardedBlock()))
    const outside = administrationPaths(APP_SOURCE).filter((path) => !guarded.has(path))
    expect(new Set(outside)).toEqual(OUTSIDE_THE_GUARD)
  })

  it('finds the guard\'s own closing tag: the block ends after the last guarded address', () => {
    const block = guardedBlock()
    expect(block.endsWith('</Route>')).toBe(true)
    expect(block).toContain('path="/administration/integrations"')
    expect(block).not.toContain('path="/mail-link/callback"')
  })
})

function signedIn(manager: boolean) {
  installFakeBackend([
    {
      method: 'GET',
      match: /\/auth\/me$/,
      handler: () => ({
        user: {
          id: 'user-1', dealershipId: 'd-1', firstName: 'Anna', lastName: 'Chef', email: 'anna@example.ch',
          phone: null, role: manager ? 'gm' : 'sales', accessRoles: ['sales'], isDealerManager: !manager,
          employmentStatus: 'active', authIdentityId: 'auth-1', status: 'active', version: 1,
          createdAt: '2026-01-01T00:00:00Z', updatedAt: '2026-01-01T00:00:00Z',
        },
        activeDealership: { id: 'd-1', legalName: 'Garage Muster AG', status: 'active' },
        memberships: [{ id: 'd-1', legalName: 'Garage Muster AG' }],
        entitlements: ALL_ENTITLEMENTS,
        writableCapabilities: ALL_GATED_CAPABILITIES,
        isActiveDealershipManager: manager,
      }),
    },
    { method: 'GET', match: /^\/dealerships\/d-1\/status$/, handler: () => ({ dealershipId: 'd-1', state: 'ok', attentionCount: 0, items: [] }) },
    { method: 'GET', match: /\/number-ranges$/, handler: () => ({ items: [] }) },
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

describe('the real route table (KAN-910 criteria 8, 9, 34)', () => {
  it('refuses a Verwaltung screen to a user without the flag of the active Betrieb', async () => {
    signedIn(false)
    renderApp('/administration/number-ranges')
    expect(await screen.findByTestId('administration-refusal')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: i18n.t('shell.administrationRefusal.toDashboard') })).toHaveAttribute('href', '/')
  })

  // KAN-963: the menu «Werkstatt» is a layout route inside the guard — a tab's address and an
  // address one of its screens had before are refused like every other Verwaltung screen.
  it.each(['/administration/workshop/parts', '/administration/workshop/labour-rates', '/administration/labour-rates'])(
    'refuses %s to a user without the flag',
    async (path) => {
      signedIn(false)
      renderApp(path)
      expect(await screen.findByTestId('administration-refusal')).toBeInTheDocument()
    },
  )

  it('opens the same screen for the Betriebs-Admin', async () => {
    signedIn(true)
    renderApp('/administration/number-ranges')
    expect(await screen.findByRole('heading', { level: 2, name: i18n.t('numberRanges.title') })).toBeInTheDocument()
    expect(screen.queryByTestId('administration-refusal')).not.toBeInTheDocument()
  })

  it('sends the old status address to /status with its query and anchor', async () => {
    signedIn(false)
    renderApp('/administration/status?item=mail#mail')
    await waitFor(() => expect(window.location.pathname).toBe('/status'))
    expect(window.location.search).toBe('?item=mail')
    expect(window.location.hash).toBe('#mail')
  })
})
