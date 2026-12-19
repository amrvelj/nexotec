// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { screen, within } from '@testing-library/react'
import i18n from '../../../../i18n'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { ALL_ENTITLEMENTS, ALL_GATED_CAPABILITIES, installFakeBackend, type FakeRoute } from '../../../../test/fakeBackend'
import type { ServiceOrderRead } from '../../../../api/types'
import { ServiceOrderDetailPage } from '../../pages/ServiceOrderDetailPage'
import { HISTORY, LABOUR_BY_TIME, ORDER_ID, TEXT_POSITION, order } from '../../test/serviceOrderFixtures'

// KAN-1175: «Prüfung nötig» on a labour position shows on the order's positions table, as the
// service catalogue shows it on a package — not only inside the position's dialog.

const t = (key: string, options?: Record<string, unknown>) => i18n.t(key, options)

const me: FakeRoute = {
  method: 'GET',
  match: /\/auth\/me$/,
  handler: () => ({
    user: {
      id: 'user-1', dealershipId: 'dealership-1', firstName: 'Sandra', lastName: 'Keller', email: 'sk@example.ch', phone: null,
      role: 'service_advisor', accessRoles: ['aftersales'], isDealerManager: false, employmentStatus: 'active',
      authIdentityId: 'auth-1', status: 'active', version: 1, createdAt: '2026-01-01T00:00:00Z', updatedAt: '2026-01-01T00:00:00Z',
    },
    activeDealership: { id: 'dealership-1', legalName: 'Garage Muster AG', status: 'active' },
    memberships: [{ id: 'dealership-1', legalName: 'Garage Muster AG' }],
    entitlements: ALL_ENTITLEMENTS,
    writableCapabilities: ALL_GATED_CAPABILITIES,
  }),
}

function renderOrder(current: ServiceOrderRead) {
  installFakeBackend([
    me,
    { method: 'GET', match: new RegExp(`^/service-orders/${ORDER_ID}$`), handler: () => current },
    { method: 'GET', match: /\/history$/, handler: () => HISTORY },
  ])
  renderWithProviders(
    <Routes>
      <Route path="/aftersales/orders/:id" element={<ServiceOrderDetailPage />} />
    </Routes>,
    { route: `/aftersales/orders/${ORDER_ID}` },
  )
}

describe('«Prüfung nötig» on the order\'s positions (KAN-1175)', () => {
  it('shows the badge on a position that needs its check, and none on the others', async () => {
    const base = order()
    const checked = { ...LABOUR_BY_TIME, checkNeeded: true }
    const plain = { ...LABOUR_BY_TIME, id: 'pos-plain', sortIndex: 3, text: 'Scheibenwischer ersetzen', checkNeeded: false }
    renderOrder(order({ jobs: [{ ...base.jobs[0], positions: [checked, TEXT_POSITION, plain], answers: [] }] }))

    const row = await screen.findByTestId(`position-${checked.id}`)
    expect(within(row).getByText(t('serviceOrder.positions.checkBadge'))).toBeInTheDocument()
    expect(within(screen.getByTestId(`position-${plain.id}`)).queryByText(t('serviceOrder.positions.checkBadge'))).toBeNull()
    expect(within(screen.getByTestId(`position-${TEXT_POSITION.id}`)).queryByText(t('serviceOrder.positions.checkBadge'))).toBeNull()
    // The catalogue's wording, the same in every language.
    expect(t('serviceOrder.positions.checkBadge')).toBe(t('serviceCatalogue.checkBadge'))
  })
})
