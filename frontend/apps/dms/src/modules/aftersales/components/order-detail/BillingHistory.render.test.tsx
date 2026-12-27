// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { screen } from '@testing-library/react'
import i18n from '../../../../i18n'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { ALL_ENTITLEMENTS, ALL_GATED_CAPABILITIES, installFakeBackend, type FakeRoute } from '../../../../test/fakeBackend'
import type { ServiceOrderHistoryRead } from '../../../../api/types'
import { ServiceOrderDetailPage } from '../../pages/ServiceOrderDetailPage'
import { JOB_ID, LABOUR_BY_TIME, ORDER_ID, TEXT_POSITION, order } from '../../test/serviceOrderFixtures'
import { formatCurrencyChf } from '../../../../shared/format'
import { formatBillMinutes } from './billingTime'

// KAN-816: what «Rechnungsbereit» leaves elsewhere on the order — the position's «Zu verrechnen»
// once its time to bill is chosen (the line and the total count it, check 14), and D3 «Verlauf»
// naming the choice, the cost ceiling and terms before → after, the package total and a choice
// a clock correction reopened.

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
  id, action, actorId: 'user-1', actorLabel: 'Sandra Keller', before, after, reason: null, createdAt: '2026-12-01T10:00:00Z',
})

const HISTORY: ServiceOrderHistoryRead = {
  items: [
    entry('h-1', 'service_order_bill_time_chosen', null, { positionId: 'p', text: 'Bremsen', choice: 'counted', minutes: '45.00' }),
    entry('h-2', 'service_order_bill_time_reopened', { positionId: 'p', choice: 'typed', minutes: '37.50' }, null),
    entry('h-3', 'service_order_billing_terms_set', { costCeiling: null, paymentTerms: null }, { costCeiling: '200.00', paymentTerms: 'net_30' }),
    entry('h-4', 'service_order_ready_for_billing', { state: 'accepted' }, { state: 'ready_for_billing', roundedTotal: '121.60', warnings: [] }),
    entry('h-5', 'service_order_clock_corrected',
      { clockId: 'c', person: 'Marco', startedAt: '2026-12-01T08:00:00Z', stoppedAt: '2026-12-01T08:30:00Z' },
      { clockId: 'c', person: 'Marco', startedAt: '2026-12-01T08:00:00Z', stoppedAt: '2026-12-01T08:50:00Z', reason: 'vergessen',
        byDesk: true, timeToBillReopened: { positionId: 'p', choice: 'counted', minutes: '45.00' } }),
    // KAN-895: more time clocked set the choice aside.
    entry('h-6', 'service_order_bill_time_clocked', { positionId: 'p', text: 'Scheiben', choice: 'offered', minutes: '90.00' },
      { positionId: 'p', text: 'Scheiben', event: 'clock_started' }),
  ],
}

function renderOrder(search: string) {
  const current = order({
    jobs: [{ ...order().jobs[0], id: JOB_ID, positions: [{ ...LABOUR_BY_TIME, timeToBillMinutes: '45.00' }, TEXT_POSITION] }],
  })
  installFakeBackend([
    me,
    { method: 'GET', match: new RegExp(`^/service-orders/${ORDER_ID}$`), handler: () => current },
    { method: 'GET', match: /\/history$/, handler: () => HISTORY },
  ])
  renderWithProviders(
    <Routes>
      <Route path="/aftersales/orders/:id" element={<ServiceOrderDetailPage />} />
    </Routes>,
    { route: `/aftersales/orders/${ORDER_ID}${search}` },
  )
}

describe('«Rechnungsbereit» on the order (KAN-816)', () => {
  it('a position whose time to bill is chosen says what is billed', async () => {
    renderOrder('')

    expect(await screen.findByTestId(`time-to-bill-${LABOUR_BY_TIME.id}`)).toHaveTextContent(
      t('serviceOrderBilling.position.toBill', { time: formatBillMinutes(t, '45.00') }),
    )
  })

  it('the history names the choice, the terms before → after, the package total and a reopened choice', async () => {
    renderOrder('?tab=history')

    expect(await screen.findByText(t('serviceOrder.history.withSubject', { action: t('serviceOrder.history.actions.service_order_bill_time_chosen'), subject: 'Bremsen' }))).toBeInTheDocument()
    expect(screen.getByText(t('serviceOrderBilling.history.time', { choice: t('serviceOrderBilling.time.chosen.counted'), time: formatBillMinutes(t, '45.00') }))).toBeInTheDocument()
    expect(screen.getByText(t('serviceOrderBilling.history.time', { choice: t('serviceOrderBilling.time.chosen.typed'), time: formatBillMinutes(t, '37.50') }))).toBeInTheDocument()
    expect(screen.getByText(t('serviceOrderBilling.history.costCeiling', { from: '—', to: formatCurrencyChf(200) }))).toBeInTheDocument()
    expect(screen.getByText(t('serviceOrderBilling.history.paymentTerms', {
      from: t('serviceOrderBilling.terms.fromRecipientOption'), to: t('serviceOrderBilling.terms.codes.net_30'),
    }))).toBeInTheDocument()
    expect(screen.getByText(t('serviceOrderBilling.history.total', { total: formatCurrencyChf(121.6) }))).toBeInTheDocument()
    expect(screen.getByText(t('serviceOrderBilling.history.reopenedByCorrection'))).toBeInTheDocument()
    // KAN-895: «Angerechnete Zeit wieder offen — es wurde weiter gestempelt», with what was chosen.
    expect(screen.getByText(t('serviceOrder.history.withSubject', { action: t('serviceOrder.history.actions.service_order_bill_time_clocked'), subject: 'Scheiben' }))).toBeInTheDocument()
    expect(screen.getByText(t('serviceOrderBilling.history.time', { choice: t('serviceOrderBilling.time.chosen.offered'), time: formatBillMinutes(t, '90.00') }))).toBeInTheDocument()
    expect(screen.queryByText(t('serviceOrder.history.otherAction'))).not.toBeInTheDocument()
  })
})
