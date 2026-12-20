// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { screen } from '@testing-library/react'
import i18n from '../../../../i18n'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { ALL_ENTITLEMENTS, ALL_GATED_CAPABILITIES, installFakeBackend, type FakeRoute } from '../../../../test/fakeBackend'
import type { ServiceOrderRead } from '../../../../api/types'
import { ServiceOrderDetailPage } from '../../pages/ServiceOrderDetailPage'
import { HISTORY, ORDER_ID, order } from '../../test/serviceOrderFixtures'

// KAN-1247: D3 «Positionen» of an order without a group invites «Gruppe hinzufügen» only while
// the order can take one; a frozen order (cancelled, «Rechnungsbereit» and later) says only that
// it has no group, beside the disabled button.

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

describe('an order without a group (KAN-1247)', () => {
  it.each(['cancelled', 'ready_for_billing'] as const)('a %s order says only that it has no group', async (state) => {
    renderOrder(order({ state, jobs: [], hasAnswerableJob: false }))

    expect(await screen.findByTestId('jobs-empty')).toHaveTextContent(t('serviceOrder.jobs.emptyFrozen'))
    expect(screen.queryByText(t('serviceOrder.jobs.empty'))).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: t('serviceOrder.actions.addJob') })).toBeDisabled()
  })

  it('an open order keeps the invitation', async () => {
    renderOrder(order({ state: 'draft', jobs: [], hasAnswerableJob: false }))

    expect(await screen.findByTestId('jobs-empty')).toHaveTextContent(t('serviceOrder.jobs.empty'))
  })

  it.each(['de', 'fr', 'it', 'en'])('«%s» has the frozen sentence, without the invitation', async (lng) => {
    await i18n.loadLanguages(lng)
    const fixed = i18n.getFixedT(lng)
    expect(i18n.exists('serviceOrder.jobs.emptyFrozen', { lng })).toBe(true)
    expect(fixed('serviceOrder.jobs.emptyFrozen')).not.toContain(fixed('serviceOrder.actions.addJob'))
  })
})
