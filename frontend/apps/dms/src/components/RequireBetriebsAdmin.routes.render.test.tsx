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

function guardedBlock(): string {
  const start = APP_SOURCE.indexOf('<Route element={<RequireBetriebsAdmin />}>')
  expect(start).toBeGreaterThan(-1)
  return APP_SOURCE.slice(start, APP_SOURCE.indexOf('</Route>', start))
}

const administrationPaths = (source: string) => [...source.matchAll(/path="(\/administration\/[^"]*)"/g)].map((m) => m[1])

describe('App.tsx: every Verwaltung address sits under RequireBetriebsAdmin (KAN-910 criterion 9)', () => {
  it('guards the twenty-one dealer screens and nothing else', () => {
    const guarded = administrationPaths(guardedBlock())
    expect(guarded).toHaveLength(21)
    expect(guarded.filter((path) => OUTSIDE_THE_GUARD.has(path))).toEqual([])
    // Every other route of the block is an /administration/ address too: no
    // module screen is refused by accident.
    expect([...guardedBlock().matchAll(/path="([^"]*)"/g)].map((m) => m[1])).toEqual(guarded)
  })

  it('leaves outside the guard only the addresses that are not the Betriebs-Admin\'s', () => {
    const guarded = new Set(administrationPaths(guardedBlock()))
    const outside = administrationPaths(APP_SOURCE).filter((path) => !guarded.has(path))
    expect(new Set(outside)).toEqual(OUTSIDE_THE_GUARD)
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
