// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Route, Routes, useLocation } from 'react-router-dom'
import { renderWithProviders } from '../../test/renderWithProviders'
import { ALL_ENTITLEMENTS, installFakeBackend } from '../../test/fakeBackend'
import { RequireBetriebsAdmin } from './RequireBetriebsAdmin'
import { MovedAddress } from './MovedAddress'

// KAN-910 PR-1 — criterion 9: a user without the active Betrieb's Betriebs-Admin flag who
// opens a Verwaltung address sees one page saying it belongs to the Betriebs-Admin, with a
// button to the Dashboard, and not the screen (presentation only; FR-A-59, A-RULE-7).
// Criterion 34 for the address PR-1 moves: /administration/status → /status, query and anchor kept.

function session({ manager, staff = false, homeManager = false }: { manager: boolean; staff?: boolean; homeManager?: boolean }) {
  return {
    user: {
      id: 'user-1', dealershipId: 'd-1', firstName: 'Anna', lastName: 'Muster', email: 'anna@example.ch',
      phone: null, role: staff ? 'admin' : 'sales', accessRoles: staff ? ['platform_admin'] : ['sales'],
      isDealerManager: homeManager, employmentStatus: 'active', authIdentityId: 'auth-1', status: 'active', version: 1,
      createdAt: '2026-01-01T00:00:00Z', updatedAt: '2026-01-01T00:00:00Z',
    },
    activeDealership: { id: 'd-1', legalName: 'Garage Nord AG', status: 'active' },
    memberships: [],
    entitlements: ALL_ENTITLEMENTS,
    isActiveDealershipManager: manager,
  }
}

function Where() {
  const location = useLocation()
  return <div data-testid="where">{`${location.pathname}${location.search}${location.hash}`}</div>
}

function app(route: string, me: ReturnType<typeof session>, names: () => unknown = () => ({ items: [] })) {
  installFakeBackend([
    { method: 'GET', match: /\/auth\/me$/, handler: () => me },
    { method: 'GET', match: /\/dealerships\/d-1\/betriebs-admins$/, handler: names },
  ])
  return renderWithProviders(
    <Routes>
      <Route element={<RequireBetriebsAdmin />}>
        <Route path="/administration/business/users" element={<div>the users screen</div>} />
      </Route>
      <Route path="/status" element={<Where />} />
      <Route path="/administration/status" element={<MovedAddress to="/status" />} />
      <Route path="/" element={<Where />} />
    </Routes>,
    { route },
  )
}

describe('a Verwaltung address without the Betriebs-Admin flag (KAN-910 criterion 9)', () => {
  it('shows the refusal page with a way to the Dashboard, not the screen', async () => {
    // The home Betrieb's flag does not count: only the active one's.
    app('/administration/business/users', session({ manager: false, homeManager: true }))
    expect(await screen.findByRole('heading', { name: 'Diese Seite gehört dem Betriebs-Admin' })).toBeInTheDocument()
    expect(screen.queryByText('the users screen')).not.toBeInTheDocument()
    await userEvent.click(screen.getByRole('link', { name: 'Zum Dashboard' }))
    await waitFor(() => expect(screen.getByTestId('where')).toHaveTextContent(/^\/$/))
  })

  it('names the Betriebs-Admins of the active Betrieb (KAN-914 criterion 9)', async () => {
    app('/administration/business/users', session({ manager: false }), () => ({
      items: [{ displayName: 'Beat Ämmer' }, { displayName: 'Carla Zürcher' }],
    }))
    expect(await screen.findByText('Ihre Betriebs-Admins: Beat Ämmer, Carla Zürcher')).toBeInTheDocument()
  })

  it('says the same without a name when the names cannot be read', async () => {
    let asked = 0
    app('/administration/business/users', session({ manager: false }), () => {
      asked += 1
      return new Response(JSON.stringify({ error: { code: 'internal', message: 'boom' } }), { status: 500 })
    })
    expect(await screen.findByRole('heading', { name: 'Diese Seite gehört dem Betriebs-Admin' })).toBeInTheDocument()
    await waitFor(() => expect(asked).toBeGreaterThan(0))
    expect(screen.queryByText(/^Ihre? Betriebs-Admin/)).not.toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Zum Dashboard' })).toBeInTheDocument()
  })

  it('shows the Betriebs-Admin of the active Betrieb the screen', async () => {
    app('/administration/business/users', session({ manager: true }))
    expect(await screen.findByText('the users screen')).toBeInTheDocument()
    expect(screen.queryByTestId('administration-refusal')).not.toBeInTheDocument()
  })

  it('shows platform staff the screen', async () => {
    app('/administration/business/users', session({ manager: false, staff: true }))
    expect(await screen.findByText('the users screen')).toBeInTheDocument()
  })
})

describe('the status page moved (KAN-910 criteria 8 and 34)', () => {
  it('redirects the old address to /status with its query string and anchor', async () => {
    app('/administration/status?item=number_ranges#detail', session({ manager: false }))
    await waitFor(() => expect(screen.getByTestId('where')).toHaveTextContent('/status?item=number_ranges#detail'))
  })
})
