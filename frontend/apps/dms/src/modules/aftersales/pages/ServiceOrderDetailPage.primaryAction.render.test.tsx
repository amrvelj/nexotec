// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { ALL_ENTITLEMENTS, ALL_GATED_CAPABILITIES, installFakeBackend } from '../../../test/fakeBackend'
import type { ServiceOrderRead } from '../../../api/types'
import { ServiceOrderDetailPage } from './ServiceOrderDetailPage'
import { HISTORY, ORDER_ID, order } from '../test/serviceOrderFixtures'

// KAN-950 (E2E 2026-12-03): «Antwort erfassen» was the primary action on an order with nothing to
// answer. An open order with no group that can take an answer (none, or every one stopped) leads
// with «Gruppe hinzufügen»; a group without a position can take one (check 150).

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

  it('an order whose every group is stopped leads with «Gruppe hinzufügen» too (D8 lists no stopped group)', async () => {
    install(order({ jobs: order().jobs.map((job) => ({ ...job, stopped: true })) }))
    renderPage()

    await screen.findByText('WA-2026-0406')
    expect(screen.queryAllByRole('button', { name: t('serviceOrder.actions.recordAnswer') }).filter(isPrimary)).toHaveLength(0)
    expect(screen.getAllByRole('button', { name: t('serviceOrder.actions.addJob') }).filter(isPrimary)).toHaveLength(1)
  })

  it('a group without a position can take an answer (check 150): «Antwort erfassen» leads, enabled', async () => {
    install(order({ jobs: order().jobs.map((job) => ({ ...job, positions: [] })) }))
    renderPage()

    await screen.findByText('WA-2026-0406')
    const answer = screen.getAllByRole('button', { name: t('serviceOrder.actions.recordAnswer') }).find(isPrimary)
    expect(answer).toBeEnabled()
  })

  it('an order with a position leads with «Antwort erfassen», enabled', async () => {
    install(order())
    renderPage()

    await screen.findByText('WA-2026-0406')
    const answer = screen.getAllByRole('button', { name: t('serviceOrder.actions.recordAnswer') }).find(isPrimary)
    expect(answer).toBeEnabled()
  })
})

// KAN-1136 (ADR-061): the overflow carries the row menu; with no group that can take an answer,
// «Antwort erfassen» there is disabled with the reason D8 would have opened on.
describe('KAN-1136: the overflow does not open D8 on a dead end', () => {
  const recordAnswer = (n: string) => n.startsWith(t('serviceOrder.actions.recordAnswer'))

  it('every group stopped: «Antwort erfassen» is disabled with «Keine Gruppe kann eine Antwort erhalten»', async () => {
    const user = userEvent.setup()
    install(order({ jobs: order().jobs.map((job) => ({ ...job, stopped: true })) }))
    renderPage()

    await screen.findByText('WA-2026-0406')
    await user.click(screen.getByRole('button', { name: t('common.moreActions') }))
    expect(await screen.findByRole('menuitem', { name: recordAnswer })).toBeDisabled()
    expect(screen.getByText(t('serviceOrder.answer.noJobs'))).toBeInTheDocument()
  })

  it('a group that can take an answer: the overflow entry is enabled', async () => {
    const user = userEvent.setup()
    install(order())
    renderPage()

    await screen.findByText('WA-2026-0406')
    await user.click(screen.getByRole('button', { name: t('common.moreActions') }))
    expect(await screen.findByRole('menuitem', { name: recordAnswer })).toBeEnabled()
    expect(screen.queryByText(t('serviceOrder.answer.noJobs'))).not.toBeInTheDocument()
  })
})
