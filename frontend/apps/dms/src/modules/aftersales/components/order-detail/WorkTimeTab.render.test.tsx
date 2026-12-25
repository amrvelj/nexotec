// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../../i18n'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { ALL_ENTITLEMENTS, ALL_GATED_CAPABILITIES, installFakeBackend, type FakeRoute } from '../../../../test/fakeBackend'
import type { OrderClockRead, ServiceOrderHistoryRead, ServiceOrderRead } from '../../../../api/types'
import { ServiceOrderDetailPage } from '../../pages/ServiceOrderDetailPage'
import { shiftDay, zurichDateTime, zurichInstant, zurichToday } from '../../../planning'
import { HISTORY, LABOUR_BY_TIME, ORDER_ID, order } from '../../test/serviceOrderFixtures'
import { typedDay } from '../../../../test/enterDate'

// KAN-814 part 4c: D3 «Arbeit & Zeit» — per labour position its offered time in its own unit and
// everybody's clocks in hours and minutes, the factor where one counts less (ruling 46), every
// correction kept beneath its clock (check 31); D21 «Korrigieren» on a stopped clock, always with a
// reason, never on a running one, never for a role that may not write; and the history's words
// for «done», «open again» and a correction.

const t = (key: string, options?: Record<string, unknown>) => i18n.t(key, options)
const DAY = zurichToday()
const at = (time: string) => zurichInstant(DAY, time)
const CLOCKS_PATH = new RegExp(`^/service-orders/${ORDER_ID}/clocks$`)

function session(writable: string[]): FakeRoute {
  return {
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
      writableCapabilities: writable,
    }),
  }
}

function clock(overrides: Partial<OrderClockRead> = {}): OrderClockRead {
  return {
    id: 'clock-dragan', serviceOrderId: ORDER_ID, orderNumber: 'WA-2026-0406', jobId: 'job-1', jobName: 'Jahresservice Flotte', jobAdditionNumber: null,
    positionId: LABOUR_BY_TIME.id, positionText: LABOUR_BY_TIME.text, userId: 'user-dragan', userLabel: 'Dragan Petrović',
    startedAt: at('08:35'), stoppedAt: at('09:15'), stopCause: 'by_person', clockedMinutes: '40.00', countedMinutes: '40.00',
    countedTimeFactor: null, corrections: [],
    ...overrides,
  }
}

const CLOCKS: OrderClockRead[] = [
  clock({
    corrections: [{
      id: 'corr-1', oldStartedAt: at('08:30'), oldStoppedAt: at('09:30'), newStartedAt: at('08:35'), newStoppedAt: at('09:15'),
      reason: 'Pause vergessen', byDesk: true, correctedByLabel: 'Sandra Keller', correctedAt: at('10:00'),
    }],
  }),
  clock({
    id: 'clock-noah', userId: 'user-noah', userLabel: 'Noah Frei', startedAt: at('10:02'), stoppedAt: null, stopCause: null,
    clockedMinutes: '13.00', countedMinutes: '6.50', countedTimeFactor: '0.50',
  }),
]

function install(current: ServiceOrderRead, { writable = ALL_GATED_CAPABILITIES, clocks = CLOCKS, history = HISTORY }: {
  writable?: string[]; clocks?: OrderClockRead[]; history?: ServiceOrderHistoryRead
} = {}) {
  return installFakeBackend([
    session(writable),
    { method: 'GET', match: new RegExp(`^/service-orders/${ORDER_ID}$`), handler: () => current },
    { method: 'GET', match: CLOCKS_PATH, handler: () => clocks },
    { method: 'GET', match: /\/history$/, handler: () => history },
    {
      method: 'POST',
      match: /\/clocks\/clock-dragan\/corrections$/,
      handler: () => ({ ...CLOCKS[0], startedAt: at('08:40') }),
    },
  ])
}

function renderTab(search = '?tab=work') {
  renderWithProviders(
    <Routes>
      <Route path="/aftersales/orders/:id" element={<ServiceOrderDetailPage />} />
    </Routes>,
    { route: `/aftersales/orders/${ORDER_ID}${search}` },
  )
}

describe('D3 «Arbeit & Zeit» (KAN-814 part 4c)', () => {
  it('KAN-1214: «Arbeit & Zeit» writes «16.12.2026 01:51» (the UI/UX Specification), in the Betrieb\'s zone under Pacific/Honolulu', async () => {
    const tz = process.env.TZ
    process.env.TZ = 'Pacific/Honolulu'
    try {
      // 00:51 UTC is 01:51 in Zurich on 16.12.2026, and still 15.12.2026 in Honolulu.
      install(order(), {
        clocks: [clock({ startedAt: '2026-12-16T00:51:00Z', stoppedAt: '2026-12-16T00:51:30Z', clockedMinutes: '0.50', countedMinutes: '0.50', corrections: [] })],
      })
      renderTab()

      const row = await screen.findByTestId('work-time-clock')
      expect(row).toHaveTextContent('Dragan Petrović · 16.12.2026 01:51–01:51 ·')
    } finally {
      process.env.TZ = tz
    }
  })

  it('shows each labour position with its offered time in AW and everybody\'s clocks, the factor and the kept corrections', async () => {
    install(order())
    renderTab()

    const position = await screen.findByTestId('work-time-position')
    expect(position).toHaveTextContent(LABOUR_BY_TIME.text)
    expect(position).toHaveTextContent(
      ['Jahresservice Flotte', t('workshop.job.offered', { time: `9 ${t('serviceOrder.timeUnit.work_units')}` }),
        t('workshop.job.clocked', { time: t('workshop.duration.minutes', { minutes: 53 }) }),
        t('workshop.job.counted', { time: t('workshop.duration.minutes', { minutes: 47 }) })].join(' · '),
    )
    const [dragan, noah] = within(position).getAllByTestId('work-time-clock')
    expect(dragan).toHaveTextContent(`Dragan Petrović · ${zurichDateTime(at('08:35'))}–09:15 · ${t('workshop.duration.minutes', { minutes: 40 })}`)
    expect(within(dragan).getByTestId('work-time-correction')).toHaveTextContent('Sandra Keller')
    expect(within(dragan).getByTestId('work-time-correction')).toHaveTextContent(
      `${zurichDateTime(at('08:30'))}–09:30 → ${zurichDateTime(at('08:35'))}–09:15`,
    )
    expect(within(dragan).getByTestId('work-time-correction')).toHaveTextContent('Pause vergessen')
    expect(noah).toHaveTextContent(`Noah Frei · ${zurichDateTime(at('10:02'))}–${t('workshop.myTimes.running')}`)
    expect(noah).toHaveTextContent(t('serviceOrder.workTime.factor', { percent: '50' }))
    // A stopped clock is corrected; a running one is not (table 3.5: «Stopped») — shown disabled, with why.
    expect(within(dragan).getByRole('button', { name: t('workshop.myTimes.correct') })).toBeEnabled()
    expect(within(noah).getByRole('button', { name: t('workshop.myTimes.correct') })).toBeDisabled()
    // The section shows no price; the positions above it do (KAN-1266).
    expect(screen.getByRole('region', { name: t('serviceOrder.tabs.work') }).textContent ?? '').not.toMatch(/CHF/)
  })

  it('D21 asks for a reason beside its field, then sends the correction with the shown times (check 31)', async () => {
    const backend = install(order())
    renderTab()
    const dragan = (await screen.findAllByTestId('work-time-clock'))[0]
    await userEvent.click(within(dragan).getByRole('button', { name: t('workshop.myTimes.correct') }))
    const dialog = await screen.findByRole('dialog', { name: t('workshop.correct.title') })
    const start = within(dialog).getByLabelText(new RegExp(`^${t('workshop.correct.start')}`))
    await userEvent.clear(start)
    await userEvent.type(start, '08:40')
    await userEvent.click(within(dialog).getByRole('button', { name: t('workshop.correct.submit') }))
    expect(await within(dialog).findByText(t('workshop.correct.missingReason'))).toBeInTheDocument()
    expect(backend.callsTo(/\/corrections$/, 'POST')).toHaveLength(0)

    await userEvent.type(within(dialog).getByLabelText(new RegExp(`^${t('workshop.correct.reason')}`)), 'Kam später')
    await userEvent.click(within(dialog).getByRole('button', { name: t('workshop.correct.submit') }))
    await waitFor(() => expect(backend.callsTo(/\/corrections$/, 'POST')).toHaveLength(1))
    const [call] = backend.callsTo(/\/corrections$/, 'POST')
    expect(call.pathname).toBe(`/service-orders/${ORDER_ID}/clocks/clock-dragan/corrections`)
    expect(call.body).toEqual({
      expectedStartedAt: at('08:35'), expectedStoppedAt: at('09:15'), startedAt: at('08:40'), stoppedAt: at('09:15'), reason: 'Kam später',
    })
    await waitFor(() => expect(backend.callsTo(CLOCKS_PATH, 'GET').length).toBeGreaterThan(1)) // read again
  })

  it('offers no «Korrigieren» to a role that may not write', async () => {
    install(order(), { writable: [] })
    renderTab()
    await screen.findAllByTestId('work-time-clock')
    expect(screen.queryByRole('button', { name: t('workshop.myTimes.correct') })).toBeNull()
  })

  it('shows «Korrigieren» disabled on an order ready for billing (ADR-061: the state, with its reason)', async () => {
    install(order({ state: 'ready_for_billing' }))
    renderTab()
    await screen.findAllByTestId('work-time-clock')
    const buttons = screen.getAllByRole('button', { name: t('workshop.myTimes.correct') })
    expect(buttons.length).toBe(2)
    expect(buttons.every((button) => (button as HTMLButtonElement).disabled)).toBe(true)
  })

  it('corrects a clock past midnight on its own days, and moves a forgotten end back to the day before', async () => {
    const yesterday = shiftDay(DAY, -1)
    const late = clock({ id: 'clock-dragan', startedAt: zurichInstant(yesterday, '16:00'), stoppedAt: at('07:30'), clockedMinutes: '930.00' })
    const backend = install(order(), { clocks: [late] })
    renderTab()
    const row = await screen.findByTestId('work-time-clock')
    // The span names both days.
    expect(row).toHaveTextContent(`${zurichDateTime(zurichInstant(yesterday, '16:00'))}–${zurichDateTime(at('07:30'))}`)
    await userEvent.click(within(row).getByRole('button', { name: t('workshop.myTimes.correct') }))
    const dialog = await screen.findByRole('dialog', { name: t('workshop.correct.title') })
    // He forgot to stop at 17:30; the next morning's start stopped it at 07:30 (ruling 28).
    const endDate = within(dialog).getByLabelText(new RegExp(`^${t('workshop.correct.endDate')}`))
    const endTime = within(dialog).getByLabelText(new RegExp(`^${t('workshop.correct.end')}`))
    expect(endDate).toHaveValue(typedDay(DAY))
    await userEvent.clear(endDate)
    await userEvent.type(endDate, typedDay(yesterday))
    await userEvent.clear(endTime)
    await userEvent.type(endTime, '17:30')
    await userEvent.type(within(dialog).getByLabelText(new RegExp(`^${t('workshop.correct.reason')}`)), 'Stopp vergessen')
    await userEvent.click(within(dialog).getByRole('button', { name: t('workshop.correct.submit') }))

    await waitFor(() => expect(backend.callsTo(/\/corrections$/, 'POST')).toHaveLength(1))
    const body = backend.callsTo(/\/corrections$/, 'POST')[0].body as Record<string, string>
    expect(body.startedAt).toBe(zurichInstant(yesterday, '16:00')) // untouched
    expect(body.stoppedAt).toBe(zurichInstant(yesterday, '17:30'))
  })

  it('reads a changed end time on the stop\'s own day when its date is left alone', async () => {
    const yesterday = shiftDay(DAY, -1)
    const night = clock({ id: 'clock-dragan', startedAt: zurichInstant(yesterday, '22:00'), stoppedAt: at('01:30'), clockedMinutes: '210.00' })
    const backend = install(order(), { clocks: [night] })
    renderTab()
    await userEvent.click(within(await screen.findByTestId('work-time-clock')).getByRole('button', { name: t('workshop.myTimes.correct') }))
    const dialog = await screen.findByRole('dialog', { name: t('workshop.correct.title') })
    const endTime = within(dialog).getByLabelText(new RegExp(`^${t('workshop.correct.end')}`))
    await userEvent.clear(endTime)
    await userEvent.type(endTime, '01:00')
    await userEvent.type(within(dialog).getByLabelText(new RegExp(`^${t('workshop.correct.reason')}`)), 'Ende früher')
    await userEvent.click(within(dialog).getByRole('button', { name: t('workshop.correct.submit') }))
    await waitFor(() => expect(backend.callsTo(/\/corrections$/, 'POST')).toHaveLength(1))
    expect((backend.callsTo(/\/corrections$/, 'POST')[0].body as Record<string, string>).stoppedAt).toBe(at('01:00'))
  })

  it('says so when the order has no labour position', async () => {
    install(order({ jobs: [] }), { clocks: [] })
    renderTab()
    expect(await screen.findByText(t('serviceOrder.workTime.noLabour'))).toBeInTheDocument()
  })
})

describe('the history speaks of the clock (KAN-814 part 4c)', () => {
  it('names a correction with its times and reason, «done» with the clocks it ended, and no position state as an order state', async () => {
    install(order(), {
      history: {
        items: [
          {
            id: 'h-c', action: 'service_order_clock_corrected', actorId: 'user-2', actorLabel: 'Sandra Keller', reason: null,
            before: { clockId: 'clock-dragan', person: 'Dragan Petrović', startedAt: at('08:30'), stoppedAt: at('09:30') },
            after: { clockId: 'clock-dragan', person: 'Dragan Petrović', correctionId: 'corr-1', startedAt: at('08:35'), stoppedAt: at('09:15'), reason: 'Pause vergessen', byDesk: true },
            createdAt: at('10:00'),
          },
          {
            id: 'h-d', action: 'service_order_position_done', actorId: 'user-lea', actorLabel: 'Lea Meier', reason: null,
            before: { positionId: LABOUR_BY_TIME.id, state: 'open' },
            after: { positionId: LABOUR_BY_TIME.id, jobId: 'job-1', text: LABOUR_BY_TIME.text, state: 'done', clocksEnded: ['Noah Frei'] },
            createdAt: at('11:00'),
          },
        ],
      },
    })
    renderTab('?tab=history')
    const entries = await screen.findAllByTestId('history-entry')
    const done = entries.find((entry) => entry.textContent?.includes(t('serviceOrder.history.actions.service_order_position_done')))
    const corrected = entries.find((entry) => entry.textContent?.includes(t('serviceOrder.history.actions.service_order_clock_corrected')))
    expect(done).toHaveTextContent(`${t('serviceOrder.history.actions.service_order_position_done')}: ${LABOUR_BY_TIME.text}`)
    expect(done).toHaveTextContent(t('serviceOrder.history.clock.ended', { people: 'Noah Frei' }))
    expect(done).not.toHaveTextContent(t('serviceOrder.history.fields.state'))
    expect(corrected).toHaveTextContent('Dragan Petrović')
    expect(corrected).toHaveTextContent('08:30–09:30')
    expect(corrected).toHaveTextContent('09:15')
    expect(corrected).toHaveTextContent(t('serviceOrder.history.reason', { reason: 'Pause vergessen' }))
  })
})
