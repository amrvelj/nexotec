// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { screen } from '@testing-library/react'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { ALL_ENTITLEMENTS, installFakeBackend, status, type FakeRoute } from '../../../test/fakeBackend'
import { ServiceOrdersListPage } from './ServiceOrdersListPage'

// KAN-1238: the right to read workshop orders was closed after the session was read (before that, the menu
// and `RequireModuleRead` answer from its `readableModules`, KAN-872). The API refuses with 403; the list
// says in one sentence that the role has no access, with no retry. Any other failure keeps «Die Aufträge
// konnten nicht geladen werden.».

const t = (key: string, options?: Record<string, unknown>) => i18n.t(key, options)

const seller: FakeRoute = {
  method: 'GET',
  match: /\/auth\/me$/,
  handler: () => ({
    user: {
      id: 'user-2', dealershipId: 'dealership-1', firstName: 'Petra', lastName: 'Verkauf', email: 'pv@example.ch', phone: null,
      role: 'sales', accessRoles: ['sales', 'inventory'], isDealerManager: false, employmentStatus: 'active',
      authIdentityId: 'auth-2', status: 'active', version: 1, createdAt: '2026-01-01T00:00:00Z', updatedAt: '2026-01-01T00:00:00Z',
    },
    activeDealership: { id: 'dealership-1', legalName: 'Garage Muster AG', status: 'active' },
    memberships: [{ id: 'dealership-1', legalName: 'Garage Muster AG' }],
    entitlements: ALL_ENTITLEMENTS,
    writableCapabilities: [],
  }),
}

const refused = () => status(403, { error: { code: 'forbidden', message: 'Your role may not do this.' } })
const failed = () => status(500, { error: { code: 'internal', message: 'Boom.' } })

function renderList(routes: FakeRoute[]) {
  installFakeBackend([seller, ...routes])
  renderWithProviders(
    <Routes>
      <Route path="/aftersales" element={<ServiceOrdersListPage />} />
    </Routes>,
    { route: '/aftersales' },
  )
}

describe('the workshop order list for a role without workshop orders (KAN-1238)', () => {
  it('a 403 on the column registry says the role has no access, once, with no retry and no grid', async () => {
    renderList([{ method: 'GET', match: /^\/service-orders\/grid-schema$/, handler: refused }])

    expect(await screen.findByTestId('service-orders-forbidden')).toHaveTextContent(t('serviceOrders.forbidden'))
    expect(screen.queryByText(t('serviceOrders.loadError'))).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: t('common.retry') })).not.toBeInTheDocument()
    // No grid and no toolbar line (KAN-1207: the queues are its tabs).
    expect(document.querySelector('[data-grid-toolbar]')).toBeNull()
    expect(screen.queryByRole('table')).not.toBeInTheDocument()
  })

  it('a 403 on the list itself says the same', async () => {
    renderList([{ method: 'GET', match: /^\/service-orders$/, handler: refused }])

    expect(await screen.findByTestId('service-orders-forbidden')).toHaveTextContent(t('serviceOrders.forbidden'))
    expect(screen.queryByText(t('serviceOrders.loadError'))).not.toBeInTheDocument()
    expect(document.querySelector('[data-grid-toolbar]')).toBeNull()
  })

  it('any other failure keeps the failed-load sentence', async () => {
    renderList([{ method: 'GET', match: /^\/service-orders$/, handler: failed }])

    expect(await screen.findByText(t('serviceOrders.loadError'))).toBeInTheDocument()
    expect(screen.queryByTestId('service-orders-forbidden')).not.toBeInTheDocument()
  })
})
