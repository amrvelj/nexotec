// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../../i18n'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { ALL_ENTITLEMENTS, ALL_GATED_CAPABILITIES, installFakeBackend, type FakeRoute } from '../../../../test/fakeBackend'
import type { ServiceOrderJobAnswerRead, ServiceOrderRead } from '../../../../api/types'
import { ServiceOrderDetailPage } from '../../pages/ServiceOrderDetailPage'
import { HISTORY, JOB_ID, LABOUR_BY_TIME, ORDER_ID, TEXT_POSITION, order } from '../../test/serviceOrderFixtures'

// KAN-1005 (ADR-278 (1), slice 2 check 213): the order shows the lines of an answer as the
// customer answered them, also after quantity and price changed — closed by default, a badge
// saying the lines changed since.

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

/** The answer as the customer gave it: 6 AW at CHF 100 net, and the text. */
const ANSWERED: NonNullable<ServiceOrderJobAnswerRead['lines']> = [
  {
    id: 'line-1', positionId: LABOUR_BY_TIME.id, kind: 'labour_time', text: LABOUR_BY_TIME.text, quantity: '6.00',
    timeUnit: 'work_units', workUnitsPerHour: '12', unitPrice: LABOUR_BY_TIME.unitPrice, lineNet: '50.00', lineGross: '54.05',
  },
  {
    id: 'line-2', positionId: TEXT_POSITION.id, kind: 'text', text: TEXT_POSITION.text, quantity: null, timeUnit: null,
    workUnitsPerHour: null, unitPrice: null, lineNet: null, lineGross: null,
  },
]

function withLines(lines: NonNullable<ServiceOrderJobAnswerRead['lines']>): ServiceOrderRead {
  const base = order()
  const job = base.jobs[0]
  return order({ jobs: [{ ...job, answers: (job.answers ?? []).map((answer) => ({ ...answer, lines })) }] })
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

describe('«Was der Kunde beantwortet hat» (KAN-1005, check 213)', () => {
  it('opens the answered lines, as kept, beside today\'s, and says they changed since', async () => {
    const user = userEvent.setup()
    renderOrder(withLines(ANSWERED))

    const block = await screen.findByTestId(`answered-lines-${JOB_ID}`)
    expect(within(block).getByText(t('serviceOrder.answer.lines.changedSince'))).toBeInTheDocument()
    expect(screen.queryByTestId(`answered-lines-table-${JOB_ID}`)).not.toBeInTheDocument()

    await user.click(within(block).getByRole('button', { name: /^Was der Kunde beantwortet hat: Angenommen/ }))

    const table = await screen.findByTestId(`answered-lines-table-${JOB_ID}`)
    // As answered: 6 AW and CHF 54.05 — the job now holds 9 AW and CHF 81.08.
    expect(within(table).getByText('6 AW')).toBeInTheDocument()
    expect(within(table).getByText("CHF 54.05")).toBeInTheDocument()
    expect(within(table).queryByText("CHF 81.08")).not.toBeInTheDocument()
    expect(within(table).getByText(TEXT_POSITION.text)).toBeInTheDocument()
  })

  it('says nothing changed when the lines are as answered', async () => {
    const same: NonNullable<ServiceOrderJobAnswerRead['lines']> = [
      { ...ANSWERED[0], quantity: '9.00', lineNet: LABOUR_BY_TIME.lineNet, lineGross: LABOUR_BY_TIME.lineGross },
      ANSWERED[1],
    ]
    renderOrder(withLines(same))

    const block = await screen.findByTestId(`answered-lines-${JOB_ID}`)
    expect(within(block).queryByText(t('serviceOrder.answer.lines.changedSince'))).not.toBeInTheDocument()
  })

  it('an answer recorded before the lines were kept shows nothing — nothing is invented', async () => {
    renderOrder(withLines([]))

    await screen.findByTestId(`last-answer-${JOB_ID}`)
    expect(screen.queryByTestId(`answered-lines-${JOB_ID}`)).not.toBeInTheDocument()
  })
})
