// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { screen } from '@testing-library/react'
import i18n from '../../../../i18n'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { ALL_ENTITLEMENTS, ALL_GATED_CAPABILITIES, installFakeBackend, type FakeRoute } from '../../../../test/fakeBackend'
import type { ServiceOrderHistoryRead } from '../../../../api/types'
import { ServiceOrderDetailPage } from '../../pages/ServiceOrderDetailPage'
import { ORDER_ID, order } from '../../test/serviceOrderFixtures'

// KAN-862 (PR-3a): D3 «Verlauf» names the VIN entered, and — when it was entered on another order of
// the car — that order, from data (`vinEnteredOn`, `toldApartFrom`), in the user's language.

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

const entry = (id: string, action: string, before: Record<string, unknown> | null, after: Record<string, unknown> | null) => ({
  id, action, actorId: 'user-1', actorLabel: 'Sandra Keller', before, after, reason: null, createdAt: '2026-12-03T10:00:00Z',
})

const HISTORY: ServiceOrderHistoryRead = {
  items: [
    entry('h-1', 'service_order_vin_entered', { state: 'draft' }, { state: 'draft', vinEnteredOn: 'SA-2026-00002' }),
    entry('h-2', 'service_order_left_stay', { stayId: 's-1' }, { toldApartFrom: 'SA-2026-00003' }),
    entry('h-3', 'service_order_joined_stay', null, { stayId: 's-2', vinEnteredOn: 'SA-2026-00004' }),
  ],
}

describe('the VIN in the order history (KAN-862)', () => {
  it('names each action and the other order in the user language, never as «other action»', async () => {
    installFakeBackend([
      me,
      { method: 'GET', match: new RegExp(`^/service-orders/${ORDER_ID}$`), handler: () => order() },
      { method: 'GET', match: /\/history$/, handler: () => HISTORY },
    ])
    renderWithProviders(
      <Routes>
        <Route path="/aftersales/orders/:id" element={<ServiceOrderDetailPage />} />
      </Routes>,
      { route: `/aftersales/orders/${ORDER_ID}?tab=history` },
    )

    expect(await screen.findByText(t('serviceOrder.history.actions.service_order_vin_entered'))).toBeInTheDocument()
    expect(screen.getByText(t('serviceOrder.history.vin.enteredOn', { order: 'SA-2026-00002' }))).toBeInTheDocument()
    expect(screen.getByText(t('serviceOrder.history.actions.service_order_left_stay'))).toBeInTheDocument()
    expect(screen.getByText(t('serviceOrder.history.vin.toldApart', { order: 'SA-2026-00003' }))).toBeInTheDocument()
    expect(screen.getByText(t('serviceOrder.history.vin.enteredOn', { order: 'SA-2026-00004' }))).toBeInTheDocument()
    expect(screen.queryByText(t('serviceOrder.history.otherAction'))).toBeNull()
  })
})
