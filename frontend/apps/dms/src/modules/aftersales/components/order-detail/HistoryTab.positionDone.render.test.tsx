// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { screen, within } from '@testing-library/react'
import i18n from '../../../../i18n'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { ALL_ENTITLEMENTS, ALL_GATED_CAPABILITIES, installFakeBackend, type FakeRoute } from '../../../../test/fakeBackend'
import type { ServiceOrderHistoryRead } from '../../../../api/types'
import { ServiceOrderDetailPage } from '../../pages/ServiceOrderDetailPage'
import { ORDER_ID, order } from '../../test/serviceOrderFixtures'

// KAN-1252: «Position erledigt» and «Wieder geöffnet» name the position in the headline and
// never read as a change of its description («Bezeichnung: — → …») — neither an entry written
// before the text stood on both sides, nor one written since. A real change still shows it.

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

function renderHistory(history: ServiceOrderHistoryRead) {
  installFakeBackend([
    me,
    { method: 'GET', match: new RegExp(`^/service-orders/${ORDER_ID}$`), handler: () => order() },
    { method: 'GET', match: /\/history$/, handler: () => history },
  ])
  renderWithProviders(
    <Routes>
      <Route path="/aftersales/orders/:id" element={<ServiceOrderDetailPage />} />
    </Routes>,
    { route: `/aftersales/orders/${ORDER_ID}?tab=history` },
  )
}

const headline = (action: string, subject: string) =>
  t('serviceOrder.history.withSubject', { action: t(`serviceOrder.history.actions.${action}`), subject })

describe('D3 «Verlauf»: a position done or opened again (KAN-1252)', () => {
  it('names the position and shows no «Bezeichnung» line, for entries written before and after the fix', async () => {
    renderHistory({
      items: [
        // As written before KAN-1252: the text in `after` only.
        entry('h-1', 'service_order_position_done', { positionId: 'p', state: 'open' },
          { positionId: 'p', jobId: 'j', text: 'Bremsen vorne', state: 'done', clocksEnded: ['Claude Werkstatt'] }),
        entry('h-2', 'service_order_position_reopened', { positionId: 'p', state: 'done', doneAt: null, doneBy: null },
          { positionId: 'p', jobId: 'j', text: 'Bremsen vorne', state: 'open' }),
        // As written since: the text on both sides.
        entry('h-3', 'service_order_position_done', { positionId: 'q', jobId: 'j', text: 'Öl wechseln', state: 'open' },
          { positionId: 'q', jobId: 'j', text: 'Öl wechseln', state: 'done', clocksEnded: [] }),
        entry('h-4', 'service_order_position_reopened', { positionId: 'q', jobId: 'j', text: 'Öl wechseln', state: 'done' },
          { positionId: 'q', jobId: 'j', text: 'Öl wechseln', state: 'open' }),
      ],
    })

    expect(await screen.findAllByText(headline('service_order_position_done', 'Bremsen vorne'))).toHaveLength(1)
    expect(screen.getByText(headline('service_order_position_reopened', 'Bremsen vorne'))).toBeInTheDocument()
    expect(screen.getByText(headline('service_order_position_done', 'Öl wechseln'))).toBeInTheDocument()
    expect(screen.getByText(headline('service_order_position_reopened', 'Öl wechseln'))).toBeInTheDocument()
    expect(screen.getByText(t('serviceOrder.history.clock.ended', { people: 'Claude Werkstatt' }))).toBeInTheDocument()
    // «Bezeichnung» heads a column of the positions behind the dialog too (KAN-1266).
    expect(within(screen.getByRole('dialog')).queryByText(t('serviceOrder.history.fields.text'))).not.toBeInTheDocument()
  })

  it('a real change of the description still shows it before → after', async () => {
    renderHistory({
      items: [entry('h-1', 'service_order_position_changed', { positionId: 'p', text: 'Bremsen' }, { positionId: 'p', text: 'Bremsen vorne' })],
    })

    expect(await within(await screen.findByRole('dialog')).findByText(t('serviceOrder.history.fields.text'))).toBeInTheDocument()
  })
})
