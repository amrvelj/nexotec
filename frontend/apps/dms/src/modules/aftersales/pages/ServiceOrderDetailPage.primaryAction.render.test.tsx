// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { ALL_ENTITLEMENTS, ALL_GATED_CAPABILITIES, installFakeBackend } from '../../../test/fakeBackend'
import type { ServiceOrderRead } from '../../../api/types'
import { ServiceOrderDetailPage } from './ServiceOrderDetailPage'
import { HISTORY, ORDER_ID, order } from '../test/serviceOrderFixtures'

// KAN-950 (E2E 2026-12-03): «Antwort erfassen» was the primary action on an order with nothing to
// answer. An open order without a group leads with «Gruppe hinzufügen»; groups without a position
// keep «Antwort erfassen», disabled with its reason (ADR-061).

const t = (key: string, options?: Record<string, unknown>) => i18n.t(key, options)

function install(current: ServiceOrderRead) {
  return installFakeBackend([
    {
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
    },
    { method: 'GET', match: new RegExp(`^/service-orders/${ORDER_ID}$`), handler: () => current },
    { method: 'GET', match: /\/history$/, handler: () => HISTORY },
    { match: /^\/contacts\/advisor-options$/, handler: () => ({ items: [] }) },
  ])
}

function renderPage() {
  renderWithProviders(
    <Routes>
      <Route path="/aftersales/orders/:id" element={<ServiceOrderDetailPage />} />
    </Routes>,
    { route: `/aftersales/orders/${ORDER_ID}` },
  )
}

// The header's primary is the one filled button (DetailHeader: primary «filled», alternative «default»).
const isPrimary = (b: HTMLElement) => b.getAttribute('data-variant') === 'filled'

describe('KAN-950: the order page leads with the step the order is at', () => {
  it('an order without a group leads with «Gruppe hinzufügen», which opens the group dialog', async () => {
    const user = userEvent.setup()
    install(order({ jobs: [] }))
    renderPage()

    await screen.findByText('WA-2026-0406')
    const buttons = screen.queryAllByRole('button', { name: t('serviceOrder.actions.recordAnswer') })
    // «Antwort erfassen» is no longer a button of its own in the header (the overflow keeps the row menu).
    expect(buttons.filter(isPrimary)).toHaveLength(0)
    const primary = screen.getAllByRole('button', { name: t('serviceOrder.actions.addJob') }).find(isPrimary)
    expect(primary).toBeDefined()
    await user.click(primary as HTMLElement)
    expect(await screen.findByRole('textbox', { name: (n) => n.startsWith(t('serviceOrder.jobs.dialog.name')) })).toBeInTheDocument()
  })

  it('groups without a position keep «Antwort erfassen», disabled with its reason', async () => {
    const user = userEvent.setup()
    const withJob = order()
    install(order({ jobs: withJob.jobs.map((job) => ({ ...job, positions: [] })) }))
    renderPage()

    await screen.findByText('WA-2026-0406')
    const answer = screen.getAllByRole('button', { name: t('serviceOrder.actions.recordAnswer') }).find(isPrimary)
    expect(answer).toBeDisabled()
    await user.hover((answer as HTMLElement).parentElement as HTMLElement)
    await waitFor(() => expect(screen.getByText(t('serviceOrder.actions.noPositions'))).toBeInTheDocument())
  })

  it('an order with a position leads with «Antwort erfassen», enabled', async () => {
    install(order())
    renderPage()

    await screen.findByText('WA-2026-0406')
    const answer = screen.getAllByRole('button', { name: t('serviceOrder.actions.recordAnswer') }).find(isPrimary)
    expect(answer).toBeEnabled()
  })
})
