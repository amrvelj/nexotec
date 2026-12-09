// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { screen, within } from '@testing-library/react'
import i18n from '../../../../i18n'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { ALL_ENTITLEMENTS, ALL_GATED_CAPABILITIES, installFakeBackend, type FakeRoute } from '../../../../test/fakeBackend'
import type { ServiceOrderJobRead, ServiceOrderRead } from '../../../../api/types'
import { ServiceOrderDetailPage } from '../../pages/ServiceOrderDetailPage'
import { HISTORY, JOB_ID, LABOUR_BY_TIME, ORDER_ID, order } from '../../test/serviceOrderFixtures'

// KAN-1005 PR-6 (slice 2, section 3.7; checks 136 and 143; Anto's D4 = B, follow-up A): D3
// «Positionen» — an asked addition is its own job, read «Ergänzung n: <name>»; a changed line that
// costs more than accepted is asked there as a whole, naming the line it replaces and the difference;
// an «Ergänzung» answered yes whose lines were taken over says so.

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

function install(current: ServiceOrderRead) {
  return installFakeBackend([
    me,
    { method: 'GET', match: new RegExp(`^/service-orders/${ORDER_ID}$`), handler: () => current },
    { method: 'GET', match: /\/history$/, handler: () => HISTORY },
  ])
}

function renderOrder() {
  renderWithProviders(
    <Routes>
      <Route path="/aftersales/orders/:id" element={<ServiceOrderDetailPage />} />
    </Routes>,
    { route: `/aftersales/orders/${ORDER_ID}` },
  )
}

describe('«Ergänzung» (KAN-1005 PR-6, checks 136 and 143)', () => {
  it('shows an «Ergänzung» job by its number and the job it adds to', async () => {
    const base = order()
    const [job] = base.jobs
    const addition: ServiceOrderJobRead = {
      ...job, id: 'job-addition', sortIndex: 2, answerState: 'waiting', answers: [], answeredAt: null, answeredBy: null,
      positions: [{ ...LABOUR_BY_TIME, id: 'pos-extra', jobId: 'job-addition' }],
      additionOfJobId: JOB_ID, additionNumber: 1,
    }
    install(order({ jobs: [job, addition] }))
    renderOrder()

    const card = await screen.findByTestId('job-job-addition')
    expect(within(card).getByText(`Ergänzung 1: ${job.name}`)).toBeInTheDocument()
    expect(within(card).getByText(t('serviceOrder.answerState.waiting'))).toBeInTheDocument()
    // The accepted job keeps its own name and its answer.
    const accepted = screen.getByTestId(`job-${JOB_ID}`)
    expect(within(accepted).getByText(job.name)).toBeInTheDocument()
    expect(within(accepted).getByText(t('serviceOrder.answerState.accepted'))).toBeInTheDocument()
  })

  it('shows the changed line on the «Ergänzung» with the line it replaces and what it costs more', async () => {
    const base = order()
    const [job] = base.jobs
    const addition: ServiceOrderJobRead = {
      ...job, id: 'job-addition', sortIndex: 2, answerState: 'waiting', answers: [], answeredAt: null, answeredBy: null,
      positions: [{
        ...LABOUR_BY_TIME, id: 'pos-copy', jobId: 'job-addition', lineGross: '216.20',
        replacesPositionId: LABOUR_BY_TIME.id, replacesText: LABOUR_BY_TIME.text, replacesLineGross: '162.15',
        replacesMoreGross: '54.05',
      }],
      additionOfJobId: JOB_ID, additionNumber: 1,
    }
    install(order({ jobs: [job, addition] }))
    renderOrder()

    const note = await screen.findByTestId('replaces-pos-copy')
    expect(note).toHaveTextContent(`Ersetzt «${LABOUR_BY_TIME.text}» (CHF 162.15): CHF 54.05 mehr als angenommen.`)
    // The accepted line itself carries no such note.
    expect(screen.queryByTestId(`replaces-${LABOUR_BY_TIME.id}`)).not.toBeInTheDocument()
  })

  it('an «Ergänzung» answered yes whose changed lines were taken over says so', async () => {
    const base = order()
    const [job] = base.jobs
    const addition: ServiceOrderJobRead = {
      ...job, id: 'job-addition', sortIndex: 2, positions: [], additionOfJobId: JOB_ID, additionNumber: 1,
    }
    install(order({ jobs: [job, addition] }))
    renderOrder()

    const note = await screen.findByTestId('taken-over-job-addition')
    expect(note).toHaveTextContent(`Angenommen und in «${job.name}» übernommen.`)
  })

  it('an «Ergänzung» still holding lines of its own after its take-over says a no or stop concerns only those', async () => {
    const base = order()
    const [job] = base.jobs
    const [line] = job.positions
    const yes = {
      ...job.answers![0], id: 'answer-addition',
      lines: [{
        id: 'kept-1', positionId: 'copy-1', replacesPositionId: line.id, kind: line.kind, text: line.text,
        quantity: null, timeUnit: null, workUnitsPerHour: null, unitPrice: null, lineNet: null, lineGross: null,
      }],
    }
    const addition: ServiceOrderJobRead = {
      ...job, id: 'job-addition', sortIndex: 2, additionOfJobId: JOB_ID, additionNumber: 1,
      positions: [{ ...line, id: 'own-1', jobId: 'job-addition' }], answers: [yes],
    }
    install(order({ jobs: [job, addition] }))
    renderOrder()

    const note = await screen.findByTestId('taken-over-job-addition')
    expect(note).toHaveTextContent(t('serviceOrder.addition.takenOverPart', { name: job.name }))
  })

  it('reads the same in every language: the number and the name stay, the words are the language’s', async () => {
    for (const [language, title] of [['fr', 'Complément 1 : X'], ['it', 'Integrazione 1: X'], ['en', 'Addition 1: X']] as const) {
      await i18n.changeLanguage(language)
      expect(t('serviceOrder.addition.title', { number: 1, name: 'X' })).toBe(title)
    }
    await i18n.changeLanguage('de')
    expect(t('serviceOrder.addition.title', { number: 1, name: 'X' })).toBe('Ergänzung 1: X')
  })
})
