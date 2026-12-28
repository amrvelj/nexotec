// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { QueryClient } from '@tanstack/react-query'
import { Link, Route, Routes } from 'react-router-dom'
import { act, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { WorkshopJobRead } from '../../../api/types'
import i18n from '../../../i18n'
import { DEFAULT_STALE_TIME_MS } from '../../../api/queryClient'
import { REQUEST_LIMIT_MS } from '../../../api/requestLimits'
import { installFakeBackend, status, type FakeRoute } from '../../../test/fakeBackend'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { at, clock, job, JOB_A, JOB_B, myDay, POS_A, POS_B, position, technicianSession } from '../test/workshopFixtures'
import { WorkshopJobPage } from './WorkshopJobPage'

// KAN-1690: two finished positions ticked off in a row, on a phone with a weak connection. The order
// has one version for all its jobs; the technician's own first «Fertig» moved it, and the second,
// sent with the version before, came back as «in der Zwischenzeit geändert».

const t = (key: string, options?: Record<string, unknown>) => i18n.t(key, options)
const BRAKES = { id: POS_B, sortIndex: 2, text: 'Beläge ersetzen' }
const DONE = { state: 'done' as const, doneAt: at('10:15'), doneByLabel: 'Lea Meier' }
const CALLS = /\/technician\/positions\/.*\/(done|reopen)$/

/** An answer held back until `release`. */
const gate = () => {
  let release = () => {}
  const opened = new Promise<void>((resolve) => (release = resolve))
  return { release: () => act(async () => release()), then: <T,>(answer: () => T) => opened.then(answer) }
}

const always: FakeRoute[] = [
  { method: 'GET', match: /\/auth\/me$/, handler: () => technicianSession },
  { method: 'GET', match: /\/technician\/today$/, handler: () => myDay() },
]
const answers = (match: RegExp, handler: () => unknown): FakeRoute => ({ method: 'POST', match, handler })
const reads = (jobId: string, handler: () => unknown): FakeRoute => ({
  method: 'GET', match: new RegExp(`/technician/jobs/${jobId}$`), handler,
})
const doneAt = (positionId: string) => new RegExp(`/technician/positions/${positionId}/done$`)

// The app keeps a job in memory after the screen is left; the harness's own client does not.
const client = () => new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: DEFAULT_STALE_TIME_MS } } })
const renderJob = (jobId = JOB_A, queryClient = client()) =>
  renderWithProviders(
    <Routes>
      <Route path="/workshop" element={<Link to={`/workshop/jobs/${JOB_B}`}>Job B</Link>} />
      <Route path="/workshop/jobs/:jobId" element={<WorkshopJobPage />} />
    </Routes>,
    { route: `/workshop/jobs/${jobId}`, queryClient },
  )

/** A position's button, found by the position's own text. */
const button = async (text: string, name: string) => {
  const card = (await screen.findByText(text)).closest<HTMLElement>('[data-testid="workshop-position"]')!
  return within(card).findByRole('button', { name })
}
const done = (text = position().text) => button(text, t('workshop.job.done'))
const reopen = (text = position().text) => button(text, t('workshop.job.reopen'))

describe('one change of the order at a time on the phone (KAN-1690)', () => {
  it('«Fertig» on a second position waits for the first one\'s answer, then goes under the new version', async () => {
    const first = gate()
    const backend = installFakeBackend([
      ...always,
      reads(JOB_A, () => job({ positions: [position(), position(BRAKES)] })),
      answers(doneAt(POS_A), () =>
        first.then(() => ({ job: job({ orderVersion: 8, positions: [position(DONE), position(BRAKES)] }), colleaguesEnded: [] }))),
      answers(doneAt(POS_B), () => ({ job: job({ orderVersion: 9, positions: [position(DONE), position({ ...BRAKES, ...DONE })] }), colleaguesEnded: [] })),
    ])
    renderJob()
    const user = userEvent.setup()
    await user.click(await done())
    await waitFor(async () => expect(await done(BRAKES.text)).toBeDisabled())
    expect(await done()).toHaveAttribute('data-loading', 'true')
    await user.click(await done(BRAKES.text))
    // The clock has no part in the version: «Start» never waits for it.
    expect(await button(BRAKES.text, t('workshop.job.start'))).toBeEnabled()

    await first.release()
    await waitFor(async () => expect(await done(BRAKES.text)).toBeEnabled())
    expect(backend.callsTo(CALLS, 'POST')).toHaveLength(1)
    await user.click(await done(BRAKES.text))
    expect(await reopen(BRAKES.text)).toBeInTheDocument()
    expect(backend.callsTo(CALLS, 'POST').map((call) => call.headers.get('If-Match'))).toEqual(['7', '8'])
  })

  it('so does «Wieder öffnen», and a refusal lets the others go on', async () => {
    const first = gate()
    const backend = installFakeBackend([
      ...always,
      reads(JOB_A, () => job({ positions: [position(DONE), position({ ...BRAKES, ...DONE })] })),
      answers(/\/reopen$/, () => first.then(() => status(500, {}))),
    ])
    renderJob()
    const user = userEvent.setup()
    await user.click(await reopen())
    await waitFor(async () => expect(await reopen(BRAKES.text)).toBeDisabled())
    await user.click(await reopen(BRAKES.text))

    await first.release()
    expect(await screen.findByRole('alert')).toBeInTheDocument()
    expect(await reopen(BRAKES.text)).toBeEnabled()
    expect(backend.callsTo(CALLS, 'POST')).toHaveLength(1)
  })

  it('a job of the same order opened again from memory waits until it knows the version «Fertig» made', async () => {
    const second = gate()
    let version = 7
    const jobB = (): WorkshopJobRead => job({ jobId: JOB_B, jobName: 'Bremsen vorne', orderVersion: version, positions: [position(BRAKES)] })
    const backend = installFakeBackend([
      ...always,
      reads(JOB_A, () => job({ orderVersion: version })),
      reads(JOB_B, () => (version === 7 ? jobB() : second.then(jobB))),
      answers(doneAt(POS_A), () => ({ job: job({ orderVersion: (version = 8), positions: [position(DONE)] }), colleaguesEnded: [] })),
      answers(doneAt(POS_B), () => ({ job: { ...jobB(), orderVersion: 9 }, colleaguesEnded: [] })),
    ])
    // Job B is read once, then job A is worked on, then job B is opened again.
    const { queryClient } = renderJob()
    await done()
    act(() => void queryClient.setQueryData(['workshop', 'job', JOB_B], jobB()))
    const user = userEvent.setup()
    await user.click(await done())
    await reopen()
    await user.click(screen.getByRole('button', { name: t('workshop.back') }))
    await user.click(await screen.findByRole('link', { name: 'Job B' }))

    expect(await done(BRAKES.text)).toBeDisabled()
    expect(await button(BRAKES.text, t('workshop.job.start'))).toBeEnabled()
    await user.click(await done(BRAKES.text))
    await second.release()
    await waitFor(async () => expect(await done(BRAKES.text)).toBeEnabled())
    await user.click(await done(BRAKES.text))
    await waitFor(() => expect(backend.callsTo(CALLS, 'POST')).toHaveLength(2))
    expect(backend.callsTo(CALLS, 'POST').map((call) => call.headers.get('If-Match'))).toEqual(['7', '8'])
  })

  it('and one opened while «Fertig» on the first job is still on its way waits for that answer too', async () => {
    const first = gate()
    let version = 7
    const jobB = (): WorkshopJobRead => job({ jobId: JOB_B, jobName: 'Bremsen vorne', orderVersion: version, positions: [position(BRAKES)] })
    const backend = installFakeBackend([
      ...always,
      reads(JOB_A, () => job({ orderVersion: version })),
      reads(JOB_B, jobB),
      answers(doneAt(POS_A), () =>
        first.then(() => ({ job: job({ orderVersion: (version = 8), positions: [position(DONE)] }), colleaguesEnded: [] }))),
      answers(doneAt(POS_B), () => ({ job: { ...jobB(), orderVersion: 9 }, colleaguesEnded: [] })),
    ])
    renderJob()
    const user = userEvent.setup()
    await user.click(await done())
    await user.click(screen.getByRole('button', { name: t('workshop.back') }))
    await user.click(await screen.findByRole('link', { name: 'Job B' }))
    expect(await done(BRAKES.text)).toBeDisabled()

    await first.release()
    await waitFor(async () => expect(await done(BRAKES.text)).toBeEnabled())
    await user.click(await done(BRAKES.text))
    await waitFor(() => expect(backend.callsTo(CALLS, 'POST')).toHaveLength(2))
    expect(backend.callsTo(CALLS, 'POST')[1].headers.get('If-Match')).toBe('8')
  })

  it('and when it cannot be read again, the screen says so and does not ask without end', async () => {
    const jobB = job({ jobId: JOB_B, orderVersion: 7, positions: [position(BRAKES)] })
    const backend = installFakeBackend([...always, reads(JOB_B, () => status(403, {}))])
    const queryClient = client()
    queryClient.setQueryData(['workshop', 'job', JOB_A], job({ orderVersion: 8 }))
    queryClient.setQueryData(['workshop', 'job', JOB_B], jobB)
    renderJob(JOB_B, queryClient)
    expect(await screen.findByText(t('workshop.job.loadError'))).toBeInTheDocument()
    await act(() => new Promise((resolve) => setTimeout(resolve, 100)))
    expect(backend.callsTo(/\/technician\/jobs\//, 'GET')).toHaveLength(1)
  })

  it('an answer read before «Fertig» never brings the version from before back', async () => {
    const started = gate()
    let version = 7
    const both = () => [version === 7 ? position() : position(DONE), position(BRAKES)]
    const running = clock({ positionId: POS_B, positionText: BRAKES.text })
    const backend = installFakeBackend([
      ...always,
      reads(JOB_A, () => job({ orderVersion: version, positions: both(), myRunningClock: version === 7 ? null : running })),
      // The clock's answer is made before «Fertig» is and arrives after it.
      answers(/\/clock$/, () => {
        const early = { job: job({ positions: both(), myRunningClock: running }), clock: running, stoppedClock: null }
        return started.then(() => early)
      }),
      answers(doneAt(POS_A), () => ({ job: job({ orderVersion: (version = 8), positions: both() }), colleaguesEnded: [] })),
      answers(doneAt(POS_B), () => ({ job: job({ orderVersion: 9 }), colleaguesEnded: [] })),
    ])
    renderJob()
    const user = userEvent.setup()
    await user.click(await button(BRAKES.text, t('workshop.job.start')))
    await user.click(await done())
    await reopen()
    await started.release()
    expect(await button(BRAKES.text, t('workshop.job.stop', { time: '08:35' }))).toBeInTheDocument()
    expect(await reopen()).toBeEnabled()
    await user.click(await done(BRAKES.text))
    await waitFor(() => expect(backend.callsTo(CALLS, 'POST')).toHaveLength(2))
    expect(backend.callsTo(CALLS, 'POST')[1].headers.get('If-Match')).toBe('8')
  })

  it('the question about a colleague is never replaced by another position\'s', async () => {
    const first = gate()
    const clocked = (label: string) =>
      status(409, { error: { code: 'conflict', message: 'x', details: { reason: 'service_order_position_colleague_clocked', people: [{ userId: label, label }] } } })
    const backend = installFakeBackend([
      ...always,
      reads(JOB_A, () => job({ positions: [position(), position(BRAKES)] })),
      answers(doneAt(POS_A), () => first.then(() => clocked('Noah Frei'))),
      answers(doneAt(POS_B), () => clocked('Mia Roth')),
    ])
    renderJob()
    const user = userEvent.setup()
    await user.click(await done())
    await user.click(await done(BRAKES.text))
    await first.release()

    const dialog = await screen.findByRole('dialog', { name: t('workshop.job.colleagueTitle') })
    expect(dialog).toHaveTextContent(t('workshop.job.colleagueText', { names: 'Noah Frei' }))
    expect(backend.callsTo(CALLS, 'POST')).toHaveLength(1)
    // The question is unanswered: the other position waits behind it.
    expect(within(screen.getAllByTestId('workshop-position')[1]).getByRole('button', { name: t('workshop.job.done'), hidden: true })).toBeDisabled()
    await user.click(within(dialog).getByRole('button', { name: t('common.cancel') }))
    await waitFor(async () => expect(await done(BRAKES.text)).toBeEnabled())
  })
})

describe('a request nobody answers, on the phone (KAN-1719)', () => {
  const NOT_ANSWERED = t('common.noAnswer.write')
  const never = () => new Promise(() => {})
  const withClock = () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'], shouldAdvanceTime: true })
    return userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
  }
  const pass = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms))
  /** The order's server: «Fertig» on the first position is saved and never answered; `read` answers the job. */
  const silentServer = (read: (job: WorkshopJobRead, readings: number) => unknown) => {
    let version = 7
    let readings = 0
    const shown = () => job({ orderVersion: version, positions: [version === 7 ? position() : position(DONE), position(BRAKES)] })
    return installFakeBackend([
      ...always,
      reads(JOB_A, () => read(shown(), (readings += 1))),
      reads(JOB_B, () => ({ ...shown(), jobId: JOB_B, jobName: 'Bremsen vorne' })),
      answers(doneAt(POS_A), () => {
        version = 8
        return never()
      }),
      answers(doneAt(POS_B), () => ({ job: job({ orderVersion: 9, positions: [position(DONE), position({ ...BRAKES, ...DONE })] }), colleaguesEnded: [] })),
    ])
  }

  afterEach(() => vi.useRealTimers())

  it('«Fertig» ends after its limit in words that it may be saved, and the next one goes once the job is read again', async () => {
    const reading = gate()
    const backend = silentServer((current, readings) => (readings === 1 ? current : reading.then(() => current)))
    renderJob()
    await done()
    const user = withClock()
    await user.click(await done())
    await pass(REQUEST_LIMIT_MS - 1_000)
    expect(screen.queryByText(NOT_ANSWERED)).not.toBeInTheDocument()
    expect(await done(BRAKES.text)).toBeDisabled()

    await pass(1_000)
    expect(await screen.findByText(NOT_ANSWERED)).toBeInTheDocument()
    expect(await done(BRAKES.text)).toBeDisabled()
    await reading.release()
    // It had been saved: the screen shows it, and the next one goes under the version it made.
    expect(await reopen()).toBeEnabled()
    await user.click(await done(BRAKES.text))
    expect(await reopen(BRAKES.text)).toBeInTheDocument()
    expect(backend.callsTo(CALLS, 'POST').map((call) => call.headers.get('If-Match'))).toEqual(['7', '8'])
  })

  it('a job that is not read again either stays on screen, says so and holds the changes until «Neu laden»', async () => {
    let silent = true
    silentServer((current, readings) => (readings > 1 && silent ? never() : current))
    renderJob()
    await done()
    const user = withClock()
    await user.click(await done())
    await pass(REQUEST_LIMIT_MS)
    expect(await screen.findByText(NOT_ANSWERED)).toBeInTheDocument()
    await pass(REQUEST_LIMIT_MS)
    const alert = await screen.findByTestId('order-not-read-again')
    expect(await done(BRAKES.text)).toBeDisabled()
    // The clock has no part in the version.
    expect(await button(BRAKES.text, t('workshop.job.start'))).toBeEnabled()

    silent = false
    await user.click(within(alert).getByRole('button', { name: t('serviceOrder.reload') }))
    await waitFor(async () => expect(await done(BRAKES.text)).toBeEnabled())
    expect(screen.queryByTestId('order-not-read-again')).not.toBeInTheDocument()
    expect(await reopen()).toBeInTheDocument()
  })

  it('sent again it goes under the same Idempotency-Key, and an answer made before the job on screen is not shown over it', async () => {
    let sent = 0
    const backend = installFakeBackend([
      ...always,
      // Somebody else reopened the position meanwhile: the order is two versions on.
      reads(JOB_A, () => job({ orderVersion: sent === 0 ? 7 : 9, positions: [position(), position(BRAKES)] })),
      answers(doneAt(POS_A), () => {
        sent += 1
        return sent === 1 ? never() : { job: job({ orderVersion: 8, positions: [position(DONE), position(BRAKES)] }), colleaguesEnded: [] }
      }),
    ])
    renderJob()
    await done()
    const user = withClock()
    await user.click(await done())
    await pass(REQUEST_LIMIT_MS)
    await waitFor(async () => expect(await done()).toBeEnabled())
    await user.click(await done())
    await waitFor(() => expect(sent).toBe(2))
    await pass(100)
    const [first, second] = backend.callsTo(CALLS, 'POST').map((call) => call.headers.get('Idempotency-Key'))
    expect(first).toBeTruthy()
    expect(second).toBe(first)
    expect(await done()).toBeInTheDocument()
  })

  it('a clock nobody answers is read again: it may run all the same', async () => {
    let running = false
    installFakeBackend([
      ...always,
      reads(JOB_A, () => job({ myRunningClock: running ? clock() : null })),
      answers(/\/clock$/, () => {
        running = true
        return never()
      }),
    ])
    renderJob()
    const start = await button(position().text, t('workshop.job.start'))
    const user = withClock()
    await user.click(start)
    await pass(REQUEST_LIMIT_MS)
    expect(await screen.findByText(NOT_ANSWERED)).toBeInTheDocument()
    expect(await button(position().text, t('workshop.job.stop', { time: '08:35' }))).toBeInTheDocument()
  })
})
