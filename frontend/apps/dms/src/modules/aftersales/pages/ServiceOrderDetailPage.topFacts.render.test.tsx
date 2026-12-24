// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { screen, within } from '@testing-library/react'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { ALL_ENTITLEMENTS, ALL_GATED_CAPABILITIES, installFakeBackend, type FakeRoute } from '../../../test/fakeBackend'
import { HISTORY, ORDER_ID, order } from '../test/serviceOrderFixtures'
import { ServiceOrderDetailPage } from './ServiceOrderDetailPage'

// KAN-1334 point 1: the order's top shows the customer's phone (to call), the car's plate and its
// mileage, each from the order's read; a missing one reads «Nicht angegeben».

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

function renderOrder(id: string, answer: () => unknown) {
  installFakeBackend([
    me,
    { method: 'GET', match: new RegExp(`^/service-orders/${id}$`), handler: answer },
    { method: 'GET', match: /\/history$/, handler: () => HISTORY },
  ])
  renderWithProviders(
    <Routes>
      <Route path="/aftersales/orders/:id" element={<ServiceOrderDetailPage />} />
    </Routes>,
    { route: `/aftersales/orders/${id}` },
  )
}


describe('the top of the order: phone, plate and mileage (KAN-1334)', () => {
  it('shows the phone as a link to call, the plate and the mileage', async () => {
    renderOrder(ORDER_ID, () => order({ contactPhone: '+41791234567', vehiclePlate: 'ZH 133401', vehicleMileage: 166402 }))

    const top = await screen.findByRole('group', { name: t('serviceOrder.top.label') })
    const call = within(top).getByRole('link', { name: t('serviceOrder.top.call', { phone: '+41791234567' }) })
    expect(call).toHaveAttribute('href', 'tel:+41791234567')
    expect(within(top).getByText('ZH 133401')).toBeInTheDocument()
    expect(within(top).getByText("166'402 km")).toBeInTheDocument()
  })

  it('reads «Nicht angegeben» for each one missing, never a dash', async () => {
    renderOrder(ORDER_ID, () => order({ contactPhone: null, vehiclePlate: null, vehicleMileage: null }))

    const top = await screen.findByRole('group', { name: t('serviceOrder.top.label') })
    expect(within(top).getAllByText(t('common.notSet'))).toHaveLength(3)
    expect(within(top).queryByRole('link')).toBeNull()
    expect(top.textContent).not.toContain('—')
  })

  it.each(['de', 'fr', 'it', 'en'])('«%s» has every text', async (lng) => {
    await i18n.loadLanguages(lng)
    for (const key of ['label', 'phone', 'plate', 'mileage', 'call']) {
      expect(i18n.exists(`serviceOrder.top.${key}`, { lng }), `${lng}:${key}`).toBe(true)
    }
  })
})
