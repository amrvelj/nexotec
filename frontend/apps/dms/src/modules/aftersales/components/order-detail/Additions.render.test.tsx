// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../../i18n'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { ALL_ENTITLEMENTS, ALL_GATED_CAPABILITIES, installFakeBackend, type FakeRoute } from '../../../../test/fakeBackend'
import type { ServiceOrderJobRead, ServiceOrderRead } from '../../../../api/types'
import { ServiceOrderDetailPage } from '../../pages/ServiceOrderDetailPage'
import { HISTORY, JOB_ID, LABOUR_BY_TIME, ORDER_ID, order } from '../../test/serviceOrderFixtures'
import type { PriceChangeRead } from './Additions'

// KAN-1005 PR-6 (slice 2, section 3.7; checks 136 and 143): D3 «Positionen» — an asked addition is
// its own job, read «Ergänzung n: <name>»; a higher price on an accepted line is its own item
// «Preisänderung» under the line, answered at the desk with the job answer's fields.

const t = (key: string, options?: Record<string, unknown>) => i18n.t(key, options)
const ANSWER_PATH = new RegExp(`^/service-orders/${ORDER_ID}/price-changes/pc-1/answer$`)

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

const OPEN_CHANGE: PriceChangeRead = {
  id: 'pc-1', positionId: LABOUR_BY_TIME.id, text: LABOUR_BY_TIME.text,
  oldNet: '100.0000', oldGross: '108.1000', newNet: '120.0000', newGross: '129.7200', diffNet: '20.0000', diffGross: '21.6200',
  raisedAt: '2026-12-09T08:00:00Z', raisedByLabel: 'Sandra Keller', state: 'open',
}

function withChange(change: PriceChangeRead): ServiceOrderRead {
  const base = order()
  const [job] = base.jobs
  return order({
    jobs: [{ ...job, positions: job.positions.map((p) => (p.id === LABOUR_BY_TIME.id ? { ...p, priceChanges: [change] } : p)) }],
  })
}

function install(current: ServiceOrderRead, answered?: ServiceOrderRead) {
  return installFakeBackend([
    me,
    { method: 'GET', match: new RegExp(`^/service-orders/${ORDER_ID}$`), handler: () => current },
    { method: 'GET', match: /\/history$/, handler: () => HISTORY },
    { method: 'POST', match: ANSWER_PATH, handler: () => answered ?? current },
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

describe('«Ergänzung» and «Preisänderung» (KAN-1005 PR-6, checks 136 and 143)', () => {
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

  it('shows an open «Preisänderung» under its line and records the answer', async () => {
    const user = userEvent.setup()
    const answered = withChange({
      ...OPEN_CHANGE, state: 'accepted', channel: 'phone', answeredAt: '2026-12-09T09:00:00Z', answeredByLabel: 'Sandra Keller',
    })
    const backend = install(withChange(OPEN_CHANGE), { ...answered, version: answered.version + 1 })
    renderOrder()

    const item = await screen.findByTestId('price-change-pc-1')
    expect(within(item).getByText(`Preisänderung «${LABOUR_BY_TIME.text}»`)).toBeInTheDocument()
    expect(within(item).getByText(t('serviceOrder.priceChange.state.open'))).toBeInTheDocument()
    expect(within(item).getByText("+CHF 20.00 je Einheit")).toBeInTheDocument()

    await user.click(within(item).getByRole('button', { name: t('serviceOrder.priceChange.answer') }))
    const dialog = await screen.findByRole('dialog')
    // Nothing refused yet: no alert when the dialog opens.
    expect(within(dialog).queryByRole('alert')).not.toBeInTheDocument()
    // A decline without a note is said at the field, and nothing is sent.
    await user.click(within(dialog).getByRole('radio', { name: t('serviceOrder.answer.result.declined') }))
    await user.click(within(dialog).getByRole('button', { name: t('serviceOrder.answer.save') }))
    expect(await within(dialog).findByText(t('serviceOrder.priceChange.noteRequired'))).toBeInTheDocument()
    expect(backend.callsTo(ANSWER_PATH, 'POST')).toHaveLength(0)

    await user.click(within(dialog).getByRole('radio', { name: t('serviceOrder.answer.result.accepted') }))
    await user.click(within(dialog).getByRole('button', { name: t('serviceOrder.answer.save') }))

    await waitFor(() => expect(backend.callsTo(ANSWER_PATH, 'POST')).toHaveLength(1))
    const [call] = backend.callsTo(ANSWER_PATH, 'POST')
    expect(call.body).toEqual({ result: 'accepted', channel: 'desk' })
    expect(call.headers.get('If-Match')).toBe(String(order().version))
    const after = await screen.findByTestId('price-change-pc-1')
    await waitFor(() => expect(within(after).getByText(t('serviceOrder.priceChange.state.accepted'))).toBeInTheDocument())
    expect(within(after).queryByRole('button', { name: t('serviceOrder.priceChange.answer') })).not.toBeInTheDocument()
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
