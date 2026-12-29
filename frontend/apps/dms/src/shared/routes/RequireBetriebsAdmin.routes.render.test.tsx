// @vitest-environment jsdom
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { afterEach, describe, expect, it } from 'vitest'
import { render, screen, waitFor, within } from '@testing-library/react'
import { MantineProvider } from '@mantine/core'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import i18n from '../../i18n'
import App from '../../App'
import { testTheme } from '../../test/testTheme'
import { ALL_ENTITLEMENTS, ALL_GATED_CAPABILITIES, installFakeBackend } from '../../test/fakeBackend'
import { ADVANCED_MENU, ADVANCED_SECTIONS, advancedSectionPath } from '../administrationMenus'

// KAN-910 PR-1 (review finding 4): the guard and the moved address through the
// real route table of App.tsx, not a table the test declares itself — so
// taking a route out from under the guard, or dropping the redirect, fails here.

/** The «Verwaltung» addresses that stay outside the guard, and why. */
const OUTSIDE_THE_GUARD = new Set([
  '/administration/legal-acceptance', // every user accepts the terms (ADR-108)
  '/administration/account-recovery', // a moved address: staff's screen, a tab of Nexotec › Betriebe
  '/administration/status', // the moved address, a redirect to /status
])

const APP_SOURCE = readFileSync(join(__dirname, '..', '..', 'App.tsx'), 'utf8')

/** The pages inside the menus of Verwaltung (KAN-910, ADR-266), the sections of «Erweitert»
 *  among them: children of a menu's route, so their paths are relative to it. */
const PAGES_IN_MENUS = [
  'company', 'locations', 'locations/:locationId', 'users', 'users/:userId', 'working-time', 'read-access', 'contact-groups', 'texts',
  'publishing',
  'stock',
  'valuations',
  'labour-rates', 'service-catalogue', 'planner-resources', 'article-groups', 'parts',
  ...ADVANCED_SECTIONS.map((section) => section.id),
]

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
  it('guards the dealer addresses and nothing else', () => {
    const guarded = administrationPaths(guardedBlock())
    // The four menus, and the twenty addresses that lead on: the nine that redirect to a tab,
    // the nine that redirect to a section of «Erweitert», and the settings screen's two
    // (shared/routes/MovedAddress.render.test.tsx).
    expect(guarded).toHaveLength(24)
    expect(guarded).toEqual(expect.arrayContaining(['/administration/business', '/administration/sales', '/administration/workshop', '/administration/advanced']))
    expect(guarded.filter((path) => OUTSIDE_THE_GUARD.has(path))).toEqual([])
    // Every other route of the block is an /administration/ address too — the pages inside
    // the menus, relative to their layout, are the only other paths: no module screen is
    // refused by accident.
    const paths = [...guardedBlock().matchAll(/path="([^"]*)"/g)].map((m) => m[1])
    expect(paths.filter((path) => !path.startsWith('/administration/'))).toEqual(PAGES_IN_MENUS)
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
    expect(block).toContain('path="/administration/settings/:area"')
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
    { method: 'GET', match: /\/contact-groups$/, handler: () => ({ items: [] }) },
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
    renderApp('/administration/advanced/number-ranges')
    expect(await screen.findByTestId('administration-refusal')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: i18n.t('shell.administrationRefusal.toDashboard') })).toHaveAttribute('href', '/')
  })

  // A menu is a layout route inside the guard (KAN-963, KAN-910 PR-2) — a tab's address, a
  // page beneath a tab and an address a screen had before are refused like every other
  // Verwaltung screen.
  it.each([
    '/administration/business/users',
    '/administration/business/locations/loc-1',
    '/administration/business/users/user-2',
    '/administration/sales/publishing',
    '/administration/sales/stock',
    '/administration/workshop/parts',
    '/administration/advanced',
    '/administration/advanced/security',
    '/administration/users',
    '/administration/labour-rates',
    '/administration/settings/planning',
  ])(
    'refuses %s to a user without the flag',
    async (path) => {
      signedIn(false)
      renderApp(path)
      expect(await screen.findByTestId('administration-refusal')).toBeInTheDocument()
    },
  )

  it('opens the same screen for the Betriebs-Admin', async () => {
    signedIn(true)
    renderApp('/administration/advanced/number-ranges')
    expect(await screen.findByRole('heading', { level: 1, name: 'Nummernkreise' })).toBeInTheDocument()
    expect(screen.queryByTestId('administration-refusal')).not.toBeInTheDocument()
  })

  // KAN-910 criteria 13 to 15, 34 and 37 on the real app: an address stored before the move
  // opens the tab, inside its menu, and the browser's tab is titled by it.
  it('sends an old address on to its tab and shows it inside the menu', async () => {
    signedIn(true)
    renderApp('/administration/contact-groups?from=notification#list')
    expect(await screen.findByRole('heading', { level: 1, name: 'Betrieb' })).toBeInTheDocument()
    expect(window.location.pathname).toBe('/administration/business/contact-groups')
    expect(window.location.search).toBe('?from=notification')
    expect(window.location.hash).toBe('#list')
    const tabs = screen.getByRole('navigation', { name: 'Betrieb' })
    expect(within(tabs).getByRole('link', { name: 'Kontaktgruppen' })).toHaveAttribute('aria-current', 'page')
    expect(await screen.findByText(i18n.t('contactGroups.subtitle'))).toBeInTheDocument()
    expect(screen.getAllByRole('heading', { level: 1 })).toHaveLength(1)
    await waitFor(() => expect(document.title).toBe('Kontaktgruppen · Nexotec'))
  })

  // Criteria 21, 24 and 39: every section of «Erweitert» on the real app — its own title, once,
  // the way back above it, and the browser's tab named by it.
  it.each(ADVANCED_SECTIONS.map((section) => [section.id, section] as const))(
    'opens Erweitert › %s with one title and the way back',
    async (_id, section) => {
      signedIn(true)
      renderApp(advancedSectionPath(section))
      const name = i18n.t(section.labelKey)
      expect(await screen.findByRole('heading', { level: 1, name })).toBeInTheDocument()
      const main = screen.getByRole('main')
      expect(within(main).getByRole('link', { name: 'Erweitert' })).toHaveAttribute('href', ADVANCED_MENU.path)
      // The layout's title alone: no page below it names itself a second time.
      expect(screen.getAllByRole('heading', { level: 1 })).toHaveLength(1)
      expect(screen.getAllByRole('heading', { name })).toHaveLength(1)
      await waitFor(() => expect(document.title).toBe(`${name} · Nexotec`))
      expect(window.location.pathname).toBe(advancedSectionPath(section))
    },
  )

  // Criterion 29: the checklist links a setting by its area; the SPA opens the screen showing it.
  it.each([
    ['labour_rates', 'Grundwerte', '/administration/advanced/base-values'],
    ['parts', 'Werkstatt', '/administration/workshop/parts'],
    ['of-a-later-release', 'Erweitert', '/administration/advanced'],
  ])('opens the screen that shows the settings of the area %s', async (area, title, address) => {
    signedIn(true)
    renderApp(`/administration/settings/${area}?from=checklist#row`)
    expect(await screen.findByRole('heading', { level: 1, name: title })).toBeInTheDocument()
    expect(window.location.pathname + window.location.search + window.location.hash).toBe(`${address}?from=checklist#row`)
  })

  it('sends the old status address to /status with its query and anchor', async () => {
    signedIn(false)
    renderApp('/administration/status?item=mail#mail')
    await waitFor(() => expect(window.location.pathname).toBe('/status'))
    expect(window.location.search).toBe('?item=mail')
    expect(window.location.hash).toBe('#mail')
  })
})
