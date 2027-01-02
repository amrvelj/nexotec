// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend, status, type FakeRoute } from '../../../test/fakeBackend'
import { PhoneStart } from '../../../shared/PhoneStart'
import { aDay, personDays } from '../../worktime/test/dayFixtures'
import { WorkshopJobPage } from './WorkshopJobPage'
import { WorkshopMyDayPage } from './WorkshopMyDayPage'
import {
  at, card, clock, job, JOB_A, JOB_B, myDay, ORDER_B, POS_A, position, technicianSession,
} from '../test/workshopFixtures'

// KAN-814 part 4b: the technician's phone — P1 «Meine Arbeiten» (his running clock, his jobs
// of today, the search over the cars in the house), P2 a job (start, stop, «Fertig» asking first
// for a colleague, «Wieder öffnen», his clocks of today with «Korrigieren»), and the start page
// that opens P1 on a phone. No price anywhere (check 25).

const t = (key: string, options?: Record<string, unknown>) => i18n.t(key, options)
const me: FakeRoute = { method: 'GET', match: /\/auth\/me$/, handler: () => technicianSession }

function renderAt(route: string) {
  return renderWithProviders(
    <Routes>
      <Route path="/" element={<PhoneStart><p>Dashboard</p></PhoneStart>} />
      <Route path="/workshop" element={<WorkshopMyDayPage />} />
      <Route path="/workshop/jobs/:jobId" element={<WorkshopJobPage />} />
    </Routes>,
    { route },
  )
}

function expectNoPrice() {
  expect(document.body.textContent ?? '').not.toMatch(/CHF|Fr\.\s|MWST|MwSt/)
}

afterEach(() => {
  vi.useRealTimers()
})

describe('P1 «Meine Arbeiten» (KAN-814 part 4b)', () => {
  it('shows his name, his running clock and his jobs of today, with the plate, the plan and no price', async () => {
    installFakeBackend([
      me,
      {
        method: 'GET',
        match: /\/technician\/today$/,
        handler: () =>
          myDay({
            runningClock: clock({ jobId: JOB_B, jobName: 'Bremsen vorne', positionText: 'Beläge ersetzen', orderNumber: 'SA-2026-00020', startedAt: at('09:32') }),
            jobs: [
              card(),
              card({
                jobId: JOB_B, jobName: 'Bremsen vorne', serviceOrderId: ORDER_B, orderNumber: 'SA-2026-00020', plate: 'VD 358352',
                vehicleLabel: 'Seat Leon · VSSZZZ5FZJR000002', answerState: 'waiting', myClockRunningSince: at('09:32'),
                planned: [{ startsAt: at('09:30'), endsAt: at('11:00'), workplaceLabel: 'Bühne 1' }],
              }),
            ],
          }),
      },
    ])
    renderAt('/workshop')

    expect(await screen.findByRole('heading', { level: 1, name: t('workshop.title') })).toBeInTheDocument()
    expect(await screen.findByTestId('workshop-me')).toHaveTextContent('Lea Meier')
    expect(screen.getByTestId('workshop-running-banner')).toHaveTextContent(
      t('workshop.running.banner', { time: '09:32', subject: 'VD 358352 · Bremsen vorne · Beläge ersetzen' }),
    )
    const cards = screen.getAllByTestId('workshop-job-card')
    expect(cards).toHaveLength(2)
    expect(cards[0]).toHaveTextContent('VD 498605')
    // KAN-942: the car is named by its plate, which stands once, as the headline.
    expect(cards[0]).toHaveTextContent('Skoda Kodiaq · SA-2026-00019')
    expect(cards[0].textContent?.match(/VD 498605/g)).toHaveLength(1)
    expect(cards[0]).toHaveTextContent(`Klimaservice · ${t('workshop.card.planned', { from: '07:30', to: '09:30' })} · Bühne 2`)
    expect(cards[1]).toHaveTextContent(t('workshop.running.chip', { time: '09:32' }))
    expect(cards[1]).toHaveTextContent(t('workshop.card.notAccepted'))
    expect(cards[0]).not.toHaveTextContent(t('workshop.card.notAccepted'))
    expectNoPrice()
  })

  it('KAN-1104: an addition job reads «Ergänzung n: <name>» on its card and in the running banner', async () => {
    installFakeBackend([
      me,
      {
        method: 'GET',
        match: /\/technician\/today$/,
        handler: () =>
          myDay({
            runningClock: clock({ jobId: JOB_B, jobName: 'Klimaservice', jobAdditionNumber: 2, positionText: 'Filter', startedAt: at('09:32') }),
            jobs: [card(), card({ jobId: JOB_B, jobAdditionNumber: 2, myClockRunningSince: at('09:32') })],
          }),
      },
    ])
    renderAt('/workshop')

    const title = t('serviceOrder.addition.title', { number: 2, name: 'Klimaservice' })
    const cards = await screen.findAllByTestId('workshop-job-card')
    expect(cards[0]).not.toHaveTextContent(title)
    expect(cards[1]).toHaveTextContent(title)
    expect(screen.getByTestId('workshop-running-banner')).toHaveTextContent(
      t('workshop.running.banner', { time: '09:32', subject: `VD 498605 · ${title} · Filter` }),
    )
  })

  it('has his own stamp and his working time of today above his work, for who stamps (KAN-1876, Z.12)', async () => {
    const backend = installFakeBackend([
      { ...me, handler: () => ({ ...technicianSession, writableCapabilities: [...technicianSession.writableCapabilities, 'own_time'] }) },
      { method: 'GET', match: /\/technician\/today$/, handler: () => myDay({ jobs: [card()] }) },
      { method: 'GET', match: /\/worktime\/my-stamp$/, handler: () => ({ stamps: true, open: null, missing: [], noticeDue: false, hoursToday: [] }) },
      { method: 'GET', match: /\/worktime\/people\/[^/]+\/days/, handler: ({ params }) => personDays([aDay(params.get('from')!)]) },
    ])
    renderAt('/workshop')
    const come = await screen.findByRole('button', { name: 'Kommen' })
    const today = await screen.findByRole('region', { name: 'Heute' })
    await within(today).findByText('Arbeitszeit 07:30 bis 12:00, 13:00 bis 17:00')
    expect(within(today).queryAllByRole('button')).toHaveLength(0)
    const first = await screen.findByTestId('workshop-job-card')
    expect(come.compareDocumentPosition(today)).toBe(Node.DOCUMENT_POSITION_FOLLOWING)
    expect(today.compareDocumentPosition(screen.getByTestId('workshop-me'))).toBe(Node.DOCUMENT_POSITION_FOLLOWING)
    expect(today.compareDocumentPosition(first)).toBe(Node.DOCUMENT_POSITION_FOLLOWING)
    expect(backend.callsTo(/\/worktime\/people\/[^/]+\/days/, 'GET')).toHaveLength(1)
  })

  it('says so when nothing is planned for him today', async () => {
    installFakeBackend([me, { method: 'GET', match: /\/technician\/today$/, handler: () => myDay({ jobs: [] }) }])
    renderAt('/workshop')
    expect(await screen.findByText(t('workshop.today.none'))).toBeInTheDocument()
  })

  it('finds a car in the house by plate after a pause in typing, and asks nothing for one letter', async () => {
    const backend = installFakeBackend([
      me,
      { method: 'GET', match: /\/technician\/today$/, handler: () => myDay({ jobs: [] }) },
      { method: 'GET', match: /\/technician\/jobs$/, handler: () => [card({ planned: [] })] },
    ])
    renderAt('/workshop')
    const box = await screen.findByRole('textbox', { name: t('workshop.search.label') })

    await userEvent.type(box, 'V')
    await new Promise((resolve) => setTimeout(resolve, 600))
    expect(backend.callsTo(/\/technician\/jobs$/, 'GET')).toHaveLength(0)

    await userEvent.type(box, 'D 49')
    expect(await screen.findByText(t('workshop.search.heading'))).toBeInTheDocument()
    await waitFor(() => expect(screen.getAllByTestId('workshop-job-card')).toHaveLength(1))
    const searches = backend.callsTo(/\/technician\/jobs$/, 'GET')
    expect(searches).toHaveLength(1) // one request for the pause, not one per key
    expect(searches[0].params.get('q')).toBe('VD 49')
  })

  it('opens the job from its card', async () => {
    installFakeBackend([
      me,
      { method: 'GET', match: /\/technician\/today$/, handler: () => myDay() },
      { method: 'GET', match: new RegExp(`/technician/jobs/${JOB_A}$`), handler: () => job() },
    ])
    renderAt('/workshop')
    await userEvent.click(await screen.findByTestId('workshop-job-card'))
    expect(await screen.findByRole('heading', { level: 1, name: 'VD 498605 · Klimaservice' })).toBeInTheDocument()
  })
})

describe('P2 a job on the phone (KAN-814 part 4b)', () => {
  const JOB_PATH = new RegExp(`/technician/jobs/${JOB_A}$`)

  it('heads with the plate and the job, shows the times per position and the note, and no price', async () => {
    installFakeBackend([
      me,
      {
        method: 'GET',
        match: JOB_PATH,
        handler: () => job({ positions: [position({ clockedNow: [{ userId: 'user-noah', label: 'Noah Frei', startedAt: at('08:00') }] })] }),
      },
    ])
    renderAt(`/workshop/jobs/${JOB_A}`)

    expect(await screen.findByRole('heading', { level: 1, name: 'VD 498605 · Klimaservice' })).toBeInTheDocument()
    expect(screen.getByTestId('workshop-job-subline')).toHaveTextContent('Skoda Kodiaq · TMBJJ7NS0K8000001 · SA-2026-00019')
    const card = screen.getByTestId('workshop-position')
    expect(card).toHaveTextContent(
      [
        t('workshop.job.offered', { time: `1.5 ${t('serviceOrder.timeUnit.hours')}` }),
        t('workshop.job.counted', { time: t('workshop.duration.hoursMinutes', { hours: 1, minutes: 47 }) }),
        t('workshop.job.clocked', { time: t('workshop.duration.hoursMinutes', { hours: 1, minutes: 53 }) }),
      ].join(' · '),
    )
    expect(card).toHaveTextContent(t('workshop.job.alsoHere', { names: 'Noah Frei' }))
    expect(within(card).getByRole('button', { name: t('workshop.job.start') })).toBeInTheDocument()
    expectNoPrice()
  })

  it('check 124: the job lists its parts with number and quantity, never a price', async () => {
    installFakeBackend([
      me,
      {
        method: 'GET',
        match: JOB_PATH,
        handler: () =>
          job({
            positions: [
              position(),
              position({
                id: 'pos-oil',
                sortIndex: 2,
                kind: 'article',
                text: 'Motorenöl 5W-30',
                time: null,
                clockedMinutes: '0',
                countedMinutes: '0',
                article: { number: 'OEL-5W30', name: 'Motorenöl 5W-30', unit: 'l' },
                quantity: '4.500',
              }),
            ],
          }),
      },
    ])
    renderAt(`/workshop/jobs/${JOB_A}`)

    const parts = await screen.findByTestId('workshop-parts')
    expect(within(parts).getByRole('heading', { name: t('workshop.job.parts') })).toBeInTheDocument()
    const part = within(parts).getByTestId('workshop-part')
    expect(part).toHaveTextContent('Motorenöl 5W-30')
    expect(part).toHaveTextContent('OEL-5W30')
    expect(part).toHaveTextContent('4.5 l')
    // A part is no labour: no Start, no «Fertig» on it — only the labour position has its card.
    expect(screen.getAllByTestId('workshop-position')).toHaveLength(1)
    expect(within(parts).queryByRole('button')).toBeNull()
    expectNoPrice()
  })

  it('KAN-1104: heads an addition job «Ergänzung n: <name>», so it is told apart from the accepted job', async () => {
    installFakeBackend([me, { method: 'GET', match: JOB_PATH, handler: () => job({ jobAdditionNumber: 1 }) }])
    renderAt(`/workshop/jobs/${JOB_A}`)

    expect(
      await screen.findByRole('heading', {
        level: 1, name: `VD 498605 · ${t('serviceOrder.addition.title', { number: 1, name: 'Klimaservice' })}`,
      }),
    ).toBeInTheDocument()
  })

  it('starts his clock without If-Match, then offers «Stopp» with its time and keeps the plate', async () => {
    const running = clock()
    const backend = installFakeBackend([
      me,
      { method: 'GET', match: JOB_PATH, handler: () => job() },
      { method: 'GET', match: /\/technician\/today$/, handler: () => myDay() },
      {
        method: 'POST',
        match: new RegExp(`/technician/positions/${POS_A}/clock$`),
        handler: () => ({ job: job({ plate: null, myRunningClock: running, myClocks: [running] }), clock: running, stoppedClock: null }),
      },
    ])
    renderAt(`/workshop/jobs/${JOB_A}`)
    await userEvent.click(await screen.findByRole('button', { name: t('workshop.job.start') }))

    expect(await screen.findByRole('button', { name: t('workshop.job.stop', { time: '08:35' }) })).toBeInTheDocument()
    expect(screen.getByRole('heading', { level: 1, name: 'VD 498605 · Klimaservice' })).toBeInTheDocument()
    const [call] = backend.callsTo(new RegExp(`/technician/positions/${POS_A}/clock$`), 'POST')
    expect(call.headers.get('If-Match')).toBeNull()
    expect(call.headers.get('Idempotency-Key')).toBeTruthy()
    expect(screen.getAllByTestId('workshop-my-clock')[0]).toHaveTextContent(`Klimaanlage prüfen · 08:35–${t('workshop.myTimes.running')}`)
  })

  it('names his clock on another job that the start stopped (ruling 28)', async () => {
    const running = clock()
    const elsewhere = clock({ id: 'clock-0', jobId: JOB_B, orderNumber: 'SA-2026-00020', positionText: 'Beläge ersetzen', stoppedAt: at('08:35') })
    installFakeBackend([
      me,
      { method: 'GET', match: JOB_PATH, handler: () => job() },
      { method: 'GET', match: /\/technician\/today$/, handler: () => myDay() },
      {
        method: 'POST',
        match: new RegExp(`/technician/positions/${POS_A}/clock$`),
        handler: () => ({ job: job({ myRunningClock: running, myClocks: [running] }), clock: running, stoppedClock: elsewhere }),
      },
    ])
    renderAt(`/workshop/jobs/${JOB_A}`)
    await userEvent.click(await screen.findByRole('button', { name: t('workshop.job.start') }))
    expect(await screen.findByTestId('workshop-stopped-elsewhere')).toHaveTextContent(
      t('workshop.job.stoppedElsewhere', { order: 'SA-2026-00020', position: 'Beläge ersetzen' }),
    )
  })

  it('says why a start is refused, in one sentence (check 26)', async () => {
    installFakeBackend([
      me,
      { method: 'GET', match: JOB_PATH, handler: () => job() },
      {
        method: 'POST',
        match: new RegExp(`/technician/positions/${POS_A}/clock$`),
        handler: () => status(409, { error: { code: 'conflict', message: 'x', details: { reason: 'service_order_clock_car_not_here' } } }),
      },
    ])
    renderAt(`/workshop/jobs/${JOB_A}`)
    await userEvent.click(await screen.findByRole('button', { name: t('workshop.job.start') }))
    expect(await screen.findByRole('alert')).toHaveTextContent(t('apiRefusal.reasons.service_order_clock_car_not_here'))
  })

  it('asks first when a colleague is clocked on the position, naming him, then sends it confirmed (check 28)', async () => {
    let asked = 0
    const backend = installFakeBackend([
      me,
      { method: 'GET', match: JOB_PATH, handler: () => job() },
      { method: 'GET', match: /\/technician\/today$/, handler: () => myDay() },
      {
        method: 'POST',
        match: new RegExp(`/technician/positions/${POS_A}/done$`),
        handler: (req) => {
          if (!(req.body as { confirmWhileClocked: boolean }).confirmWhileClocked) {
            asked += 1
            return status(409, {
              error: { code: 'conflict', message: 'x', details: { reason: 'service_order_position_colleague_clocked', people: [{ userId: 'user-noah', label: 'Noah Frei' }] } },
            })
          }
          return {
            job: job({ orderVersion: 8, positions: [position({ state: 'done', doneAt: at('10:15'), doneByLabel: 'Lea Meier' })] }),
            colleaguesEnded: [{ userId: 'user-noah', label: 'Noah Frei', startedAt: at('08:00') }],
          }
        },
      },
    ])
    renderAt(`/workshop/jobs/${JOB_A}`)
    await userEvent.click(await screen.findByRole('button', { name: t('workshop.job.done') }))

    const dialog = await screen.findByRole('dialog', { name: t('workshop.job.colleagueTitle') })
    expect(dialog).toHaveTextContent(t('workshop.job.colleagueText', { names: 'Noah Frei' }))
    await userEvent.click(within(dialog).getByRole('button', { name: t('workshop.job.colleagueConfirm') }))

    expect(await screen.findByText(t('workshop.job.doneBy', { name: 'Lea Meier', time: '10:15' }))).toBeInTheDocument()
    expect(screen.getByRole('button', { name: t('workshop.job.reopen') })).toBeInTheDocument()
    expect(asked).toBe(1)
    const calls = backend.callsTo(new RegExp(`/technician/positions/${POS_A}/done$`), 'POST')
    expect(calls.map((c) => c.body)).toEqual([{ confirmWhileClocked: false }, { confirmWhileClocked: true }])
    expect(calls.every((c) => c.headers.get('If-Match') === '7')).toBe(true)
  })

  it('corrects his own stopped clock of today with the shown times and Zurich instants (check 30)', async () => {
    const stopped = clock({ stoppedAt: at('09:10'), clockedMinutes: '35.00', countedMinutes: '35.00' })
    const backend = installFakeBackend([
      me,
      { method: 'GET', match: JOB_PATH, handler: () => job({ myClocks: [stopped] }) },
      { method: 'GET', match: /\/technician\/today$/, handler: () => myDay() },
      { method: 'POST', match: /\/technician\/clocks\/clock-1\/corrections$/, handler: () => ({ ...stopped, startedAt: at('08:30'), corrections: [] }) },
    ])
    renderAt(`/workshop/jobs/${JOB_A}`)
    const row = await screen.findByTestId('workshop-my-clock')
    expect(row).toHaveTextContent(`Klimaanlage prüfen · 08:35–09:10 · ${t('workshop.duration.minutes', { minutes: 35 })}`)
    await userEvent.click(within(row).getByRole('button', { name: t('workshop.myTimes.correct') }))

    const dialog = await screen.findByRole('dialog', { name: t('workshop.correct.title') })
    const start = within(dialog).getByLabelText(t('workshop.correct.start'), { exact: false })
    await userEvent.clear(start)
    await userEvent.type(start, '08:30')
    await userEvent.click(within(dialog).getByRole('button', { name: t('workshop.correct.submit') }))

    await waitFor(() => expect(backend.callsTo(/\/corrections$/, 'POST')).toHaveLength(1))
    const [call] = backend.callsTo(/\/corrections$/, 'POST')
    expect(call.body).toEqual({
      expectedStartedAt: at('08:35'),
      expectedStoppedAt: at('09:10'),
      startedAt: at('08:30'),
      stoppedAt: at('09:10'),
      reason: null,
    })
    await waitFor(() => expect(screen.queryByRole('dialog', { name: t('workshop.correct.title') })).toBeNull())
  })
})

describe('P2, the rest of the job (KAN-814 part 4b, review)', () => {
  const JOB_PATH = new RegExp(`/technician/jobs/${JOB_A}$`)
  /** An instant with seconds, as a clock chained to the one before it carries them. */
  const withSeconds = (time: string, seconds: string) => at(time).replace(/:00([+-])/, `:${seconds}$1`)

  it('sends back the exact instant of a time he did not change, seconds included', async () => {
    const stopped = clock({ startedAt: withSeconds('09:30', '41'), stoppedAt: withSeconds('10:05', '12'), clockedMinutes: '34.52' })
    const backend = installFakeBackend([
      me,
      { method: 'GET', match: JOB_PATH, handler: () => job({ myClocks: [stopped] }) },
      { method: 'GET', match: /\/technician\/today$/, handler: () => myDay() },
      { method: 'POST', match: /\/corrections$/, handler: () => ({ ...stopped, corrections: [] }) },
    ])
    renderAt(`/workshop/jobs/${JOB_A}`)
    await userEvent.click(within(await screen.findByTestId('workshop-my-clock')).getByRole('button', { name: t('workshop.myTimes.correct') }))
    const dialog = await screen.findByRole('dialog', { name: t('workshop.correct.title') })
    const end = within(dialog).getByLabelText(t('workshop.correct.end'), { exact: false })
    await userEvent.clear(end)
    await userEvent.type(end, '10:00')
    await userEvent.click(within(dialog).getByRole('button', { name: t('workshop.correct.submit') }))

    await waitFor(() => expect(backend.callsTo(/\/corrections$/, 'POST')).toHaveLength(1))
    const body = backend.callsTo(/\/corrections$/, 'POST')[0].body as Record<string, string>
    expect(body.startedAt).toBe(withSeconds('09:30', '41')) // untouched: the very instant, never 09:30:00
    expect(body.stoppedAt).toBe(at('10:00'))
  })

  it('says beside the field that a time is missing, and sends nothing', async () => {
    const stopped = clock({ stoppedAt: at('09:10') })
    const backend = installFakeBackend([me, { method: 'GET', match: JOB_PATH, handler: () => job({ myClocks: [stopped] }) }])
    renderAt(`/workshop/jobs/${JOB_A}`)
    await userEvent.click(within(await screen.findByTestId('workshop-my-clock')).getByRole('button', { name: t('workshop.myTimes.correct') }))
    const dialog = await screen.findByRole('dialog', { name: t('workshop.correct.title') })
    await userEvent.clear(within(dialog).getByLabelText(t('workshop.correct.start'), { exact: false }))
    await userEvent.click(within(dialog).getByRole('button', { name: t('workshop.correct.submit') }))
    expect(await within(dialog).findByText(t('workshop.correct.missingTime'))).toBeInTheDocument()
    expect(backend.callsTo(/\/corrections$/, 'POST')).toHaveLength(0)
  })

  it('stops his clock without If-Match and offers «Start» again', async () => {
    const running = clock()
    const backend = installFakeBackend([
      me,
      { method: 'GET', match: JOB_PATH, handler: () => job({ myRunningClock: running, myClocks: [running] }) },
      { method: 'GET', match: /\/technician\/today$/, handler: () => myDay() },
      {
        method: 'POST',
        match: /\/technician\/clocks\/clock-1\/stop$/,
        handler: () => ({ job: job({ plate: null, myClocks: [{ ...running, stoppedAt: at('09:10') }] }), clock: { ...running, stoppedAt: at('09:10') } }),
      },
    ])
    renderAt(`/workshop/jobs/${JOB_A}`)
    await userEvent.click(await screen.findByRole('button', { name: t('workshop.job.stop', { time: '08:35' }) }))
    expect(await screen.findByRole('button', { name: t('workshop.job.start') })).toBeInTheDocument()
    expect(backend.callsTo(/\/stop$/, 'POST')[0].headers.get('If-Match')).toBeNull()
  })

  it('opens a done position again with the order\'s version as If-Match (check 29)', async () => {
    const backend = installFakeBackend([
      me,
      { method: 'GET', match: JOB_PATH, handler: () => job({ positions: [position({ state: 'done', doneAt: at('10:15'), doneByLabel: 'Lea Meier' })] }) },
      { method: 'GET', match: /\/technician\/today$/, handler: () => myDay() },
      { method: 'POST', match: new RegExp(`/technician/positions/${POS_A}/reopen$`), handler: () => job({ orderVersion: 8 }) },
    ])
    renderAt(`/workshop/jobs/${JOB_A}`)
    await userEvent.click(await screen.findByRole('button', { name: t('workshop.job.reopen') }))
    expect(await screen.findByRole('button', { name: t('workshop.job.done') })).toBeInTheDocument()
    expect(backend.callsTo(/\/reopen$/, 'POST')[0].headers.get('If-Match')).toBe('7')
  })

  it('KAN-894: «Wieder öffnen» keeps its width beside a long «Erledigt von …»; the line wraps instead', async () => {
    // jsdom has no layout: this pins the flex contract the phone-width screenshot checks by eye.
    installFakeBackend([
      me,
      {
        method: 'GET',
        match: JOB_PATH,
        handler: () =>
          job({ positions: [position({ state: 'done', doneAt: at('10:15'), doneByLabel: 'Anna-Lena Müller-Hofstetter' })] }),
      },
      { method: 'GET', match: /\/technician\/today$/, handler: () => myDay() },
    ])
    renderAt(`/workshop/jobs/${JOB_A}`)
    const reopen = await screen.findByRole('button', { name: t('workshop.job.reopen') })
    expect(reopen.style.flexShrink).toBe('0')
    const doneBy = screen.getByTestId('workshop-done-by')
    expect(doneBy).toHaveTextContent('Anna-Lena Müller-Hofstetter')
    expect(doneBy.style.minWidth).toBe('0px')
    expect(doneBy.style.flex).toMatch(/^1/)
  })

  it('KAN-1129 PR-4c (ADR-361): heads with the plate also while the car is not in the house, and says it is not here', async () => {
    installFakeBackend([me, { method: 'GET', match: JOB_PATH, handler: () => job({ carHere: false, plate: 'VD 498605' }) }])
    renderAt(`/workshop/jobs/${JOB_A}`)
    expect(await screen.findByRole('heading', { level: 1, name: 'VD 498605 · Klimaservice' })).toBeInTheDocument()
    expect(screen.getByText(t('workshop.card.carNotHere'))).toBeInTheDocument()
  })

  it('says a cancelled order is cancelled, not ready for billing', async () => {
    installFakeBackend([me, { method: 'GET', match: JOB_PATH, handler: () => job({ orderState: 'cancelled' }) }])
    renderAt(`/workshop/jobs/${JOB_A}`)
    expect(await screen.findByText(t('workshop.job.cancelled'))).toBeInTheDocument()
    expect(screen.queryByText(t('workshop.job.readyForBilling'))).toBeNull()
  })

  it('KAN-888: shows an open failed check with its note in full, who and when', async () => {
    const note = `${'Bremsflüssigkeit hinten links nicht entlüftet. '.repeat(4)}Bitte Bremsweg prüfen.`
    installFakeBackend([
      me,
      {
        method: 'GET',
        match: JOB_PATH,
        handler: () => job({ failedCheck: { note, checkedByLabel: 'Sandra Kundendienst', checkedAt: '2026-12-01T09:30:00Z' } }),
      },
    ])
    renderAt(`/workshop/jobs/${JOB_A}`)
    const alert = await screen.findByTestId('workshop-check-failed')
    expect(alert).toHaveTextContent(t('workshop.job.checkFailed'))
    expect(screen.getByTestId('workshop-check-failed-note').textContent).toBe(note)
    // The Betrieb's zone (Europe/Zurich), whatever the phone's own, like every time on the phone.
    expect(alert).toHaveTextContent('Sandra Kundendienst · 01.12.2026 10:30')
  })

  it('KAN-888: shows no fail when none is open', async () => {
    installFakeBackend([me, { method: 'GET', match: JOB_PATH, handler: () => job({ failedCheck: null }) }])
    renderAt(`/workshop/jobs/${JOB_A}`)
    expect(await screen.findByTestId('workshop-job-subline')).toBeInTheDocument()
    expect(screen.queryByTestId('workshop-check-failed')).toBeNull()
  })

  it('KAN-1175: a position with «Prüfung nötig» says so on its card; one without does not', async () => {
    installFakeBackend([
      me,
      {
        method: 'GET',
        match: JOB_PATH,
        handler: () =>
          job({
            positions: [
              position({ checkNeeded: true }),
              position({ id: 'pos-other', text: 'Innenraumfilter ersetzen', sortIndex: 2, checkNeeded: false }),
            ],
          }),
      },
    ])
    renderAt(`/workshop/jobs/${JOB_A}`)
    const [checked, plain] = await screen.findAllByTestId('workshop-position')
    expect(within(checked).getByText(t('workshop.job.checkBadge'))).toBeInTheDocument()
    expect(within(plain).queryByText(t('workshop.job.checkBadge'))).toBeNull()
    // KAN-1175: the phone says it in the catalogue's words.
    expect(t('workshop.job.checkBadge')).toBe(t('serviceCatalogue.checkBadge'))
  })
})

describe('the start page on a phone (KAN-814 part 4b)', () => {
  function widthIs(phone: boolean) {
    vi.spyOn(window, 'matchMedia').mockImplementation(
      (query: string) =>
        ({ matches: phone && query.includes('max-width'), media: query, onchange: null, addListener: vi.fn(), removeListener: vi.fn(),
          addEventListener: vi.fn(), removeEventListener: vi.fn(), dispatchEvent: vi.fn() }) as unknown as MediaQueryList,
    )
  }

  afterEach(() => vi.restoreAllMocks())

  it('opens his day for a person who clocks', async () => {
    widthIs(true)
    installFakeBackend([me, { method: 'GET', match: /\/technician\/today$/, handler: () => myDay({ jobs: [] }) }])
    renderAt('/')
    expect(await screen.findByRole('heading', { level: 1, name: t('workshop.title') })).toBeInTheDocument()
  })

  it('stays the dashboard on a desktop, and on a phone for a person who does not clock', async () => {
    widthIs(false)
    installFakeBackend([me])
    const first = renderAt('/')
    expect(await screen.findByText('Dashboard')).toBeInTheDocument()
    first.unmount()

    widthIs(true)
    installFakeBackend([{ ...me, handler: () => ({ ...technicianSession, user: { ...technicianSession.user, id: 'user-desk' }, writableCapabilities: ['service_orders'] }) }])
    renderAt('/')
    expect(await screen.findByText('Dashboard')).toBeInTheDocument()
  })

  it('stays the dashboard on a phone in a Betrieb without Aftersales', async () => {
    widthIs(true)
    installFakeBackend([{ ...me, handler: () => ({ ...technicianSession, entitlements: ['sales'] }) }])
    renderAt('/')
    expect(await screen.findByText('Dashboard')).toBeInTheDocument()
  })
})
