// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { QueryClient } from '@tanstack/react-query'
import { Route, Routes } from 'react-router-dom'
import { act, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { DEFAULT_STALE_TIME_MS } from '../../../api/queryClient'
import { REQUEST_LIMIT_MS } from '../../../api/requestLimits'
import { installFakeBackend, status, type FakeRoute } from '../../../test/fakeBackend'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { at, card, clock, job, JOB_A, JOB_B, myDay, ORDER_B, POS_B, position, technicianSession } from '../test/workshopFixtures'
import { WorkshopJobPage } from './WorkshopJobPage'
import { WorkshopMyDayPage } from './WorkshopMyDayPage'
import { WorkshopNotificationsPage } from './WorkshopNotificationsPage'

// KAN-1702: a technician taps «Fertig» and goes back to «Heute» before the answer is there. The
// refusal stood in the state of the page he had left, so he believed the job finished while the
// desk saw it open.

const t = (key: string, options?: Record<string, unknown>) => i18n.t(key, options)
const refusal = (reason: string, details: Record<string, unknown> = {}) =>
  status(409, { error: { code: 'conflict', message: 'x', details: { reason, ...details } } })
const FROZEN = 'service_order_frozen'
const COLLEAGUE = 'service_order_position_colleague_clocked'
const SUBJECT_A = 'VD 498605 · Klimaservice · Klimaanlage prüfen'
const said = (pressed: string, subject = SUBJECT_A) => t('workshop.refused.title', { pressed, subject })

/** An answer held back until `release`. */
const gate = () => {
  let release = () => {}
  const opened = new Promise<void>((resolve) => (release = resolve))
  return { release: () => act(async () => release()), then: <T,>(answer: () => T) => opened.then(answer) }
}

const answers = (match: RegExp, handler: () => unknown): FakeRoute => ({ method: 'POST', match, handler })
const DONE = /\/technician\/positions\/pos-a\/done$/
const jobB = () =>
  job({
    jobId: JOB_B, jobName: 'Bremsen vorne', serviceOrderId: ORDER_B, orderNumber: 'SA-2026-00020', plate: 'VD 358352',
    vehicleLabel: 'VD 358352 · Seat Leon', positions: [position({ id: POS_B, text: 'Beläge ersetzen' })],
  })

function phone(...routes: FakeRoute[]) {
  const backend = installFakeBackend([
    ...routes,
    { method: 'GET', match: /\/auth\/me$/, handler: () => technicianSession },
    {
      method: 'GET', match: /\/technician\/today$/,
      handler: () => myDay({ jobs: [card(), card({ jobId: JOB_B, jobName: 'Bremsen vorne', plate: 'VD 358352', serviceOrderId: ORDER_B })] }),
    },
    { method: 'GET', match: /\/technician\/jobs\/job-a$/, handler: () => job() },
    { method: 'GET', match: /\/technician\/jobs\/job-b$/, handler: jobB },
    { method: 'GET', match: /\/me\/notifications$/, handler: () => ({ items: [], nextCursor: null }) },
  ])
  renderWithProviders(
    <Routes>
      <Route path="/workshop" element={<WorkshopMyDayPage />} />
      <Route path="/workshop/jobs/:jobId" element={<WorkshopJobPage />} />
      <Route path="/workshop/notifications" element={<WorkshopNotificationsPage />} />
    </Routes>,
    {
      route: `/workshop/jobs/${JOB_A}`,
      // The app keeps what was read after a screen is left; the harness's own client does not.
      queryClient: new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: DEFAULT_STALE_TIME_MS } } }),
    },
  )
  return backend
}

const press = (name: string) => screen.findByRole('button', { name })
const back = () => press(t('workshop.back'))
const today = () => screen.findByRole('heading', { level: 1, name: t('workshop.title') })
const openCard = async (plate: string) =>
  (await screen.findAllByTestId('workshop-job-card')).find((entry) => entry.textContent?.includes(plate))!
const theRefusal = () => screen.findByTestId('workshop-refused')

afterEach(() => vi.useRealTimers())

describe('a change refused after its job was left (KAN-1702)', () => {
  it('«Fertig» refused is said on «Heute» and wherever he goes from there, naming the button and the job', async () => {
    const answer = gate()
    phone(answers(DONE, () => answer.then(() => refusal(FROZEN))))
    const user = userEvent.setup()
    await user.click(await press(t('workshop.job.done')))
    await user.click(await back())
    await today()
    expect(screen.queryByTestId('workshop-refused')).not.toBeInTheDocument()

    await answer.release()
    const alert = await theRefusal()
    expect(alert).toHaveAttribute('role', 'alert')
    expect(alert).toHaveTextContent(said(t('workshop.job.done')))
    expect(alert).toHaveTextContent(t(`apiRefusal.reasons.${FROZEN}`))

    await user.click(await press(t('shell.phoneMenu.open')))
    await user.click(await screen.findByRole('menuitem', { name: t('workshop.menu.notifications') }))
    await screen.findByRole('heading', { level: 1, name: t('notifications.title') })
    expect(await theRefusal()).toHaveTextContent(said(t('workshop.job.done')))

    await user.click(within(await theRefusal()).getByRole('button', { name: t('common.dismiss') }))
    await waitFor(() => expect(screen.queryByTestId('workshop-refused')).not.toBeInTheDocument())
    await user.click(await back())
    await today()
    expect(screen.queryByTestId('workshop-refused')).not.toBeInTheDocument()
  })

  it('on another job\'s page it names its own job and leads there', async () => {
    const answer = gate()
    const backend = phone(answers(DONE, () => answer.then(() => refusal(FROZEN))))
    const user = userEvent.setup()
    await user.click(await press(t('workshop.job.done')))
    await user.click(await back())
    await user.click(await openCard('VD 358352'))
    await screen.findByRole('heading', { level: 1, name: 'VD 358352 · Bremsen vorne' })

    await answer.release()
    expect(await theRefusal()).toHaveTextContent(said(t('workshop.job.done')))
    // The other job's own changes do not wait for it, and one of them does not take it away.
    expect(await press(t('workshop.job.done'))).toBeEnabled()
    await user.click(await press(t('workshop.job.start')))
    await waitFor(() => expect(backend.callsTo(/\/clock$/, 'POST')).toHaveLength(1))
    expect((await screen.findAllByTestId('workshop-refused'))[0]).toHaveTextContent(said(t('workshop.job.done')))

    await user.click(within(screen.getAllByTestId('workshop-refused')[0]).getByRole('button', { name: t('workshop.refused.open') }))
    expect(await screen.findByRole('heading', { level: 1, name: 'VD 498605 · Klimaservice' })).toBeInTheDocument()
    const own = screen.getAllByTestId('workshop-refused').find((entry) => entry.textContent?.includes('Klimaservice'))!
    expect(within(own).queryByRole('button', { name: t('workshop.refused.open') })).not.toBeInTheDocument()
  })

  it('stays when he saw it on the job and left without closing it, until the job\'s next change', async () => {
    let refused = true
    phone(
      answers(DONE, () =>
        refused
          ? refusal(FROZEN)
          : { job: job({ orderVersion: 8, positions: [position({ state: 'done', doneAt: at('10:15'), doneByLabel: 'Lea Meier' })] }), colleaguesEnded: [] }),
    )
    const user = userEvent.setup()
    await user.click(await press(t('workshop.job.done')))
    expect(await theRefusal()).toHaveTextContent(t(`apiRefusal.reasons.${FROZEN}`))
    await user.click(await back())
    await today()
    expect(await theRefusal()).toHaveTextContent(said(t('workshop.job.done')))

    await user.click(await openCard('VD 498605'))
    refused = false
    await user.click(await press(t('workshop.job.done')))
    expect(await press(t('workshop.job.reopen'))).toBeInTheDocument()
    expect(screen.queryByTestId('workshop-refused')).not.toBeInTheDocument()
    await user.click(await back())
    await today()
    expect(screen.queryByTestId('workshop-refused')).not.toBeInTheDocument()
  })

  it('says that «Fertig» still asks about a colleague, and the job asks again with the names of then', async () => {
    const answer = gate()
    let label = 'Noah Frei'
    const backend = phone(answers(DONE, () => answer.then(() => refusal(COLLEAGUE, { people: [{ userId: 'user-n', label }] }))))
    const user = userEvent.setup()
    await user.click(await press(t('workshop.job.done')))
    await user.click(await back())
    await today()
    await answer.release()
    const alert = await theRefusal()
    expect(alert).toHaveTextContent(said(t('workshop.job.done')))
    expect(alert).toHaveTextContent(t(`apiRefusal.reasons.${COLLEAGUE}`))

    await user.click(within(alert).getByRole('button', { name: t('workshop.refused.open') }))
    label = 'Mia Roth'
    await user.click(await press(t('workshop.job.done')))
    const dialog = await screen.findByRole('dialog', { name: t('workshop.job.colleagueTitle') })
    expect(dialog).toHaveTextContent(t('workshop.job.colleagueText', { names: 'Mia Roth' }))
    // The question is asked once, not beside its own refusal.
    expect(screen.queryByTestId('workshop-refused')).not.toBeInTheDocument()
    expect(backend.callsTo(DONE, 'POST').map((call) => (call.body as { confirmWhileClocked: boolean }).confirmWhileClocked)).toEqual([false, false])

    await user.click(within(dialog).getByRole('button', { name: t('common.cancel') }))
    await user.click(await back())
    await today()
    expect(screen.queryByTestId('workshop-refused')).not.toBeInTheDocument()
  })

  it('so are a clock and a corrected time', async () => {
    const answer = gate()
    const stopped = clock({ stoppedAt: at('10:40') })
    phone(
      { method: 'GET', match: /\/technician\/jobs\/job-a$/, handler: () => job({ myClocks: [stopped] }) },
      answers(/\/positions\/pos-a\/clock$/, () => answer.then(() => refusal('service_order_clock_car_not_here'))),
      answers(/\/clocks\/clock-1\/corrections$/, () => refusal('service_order_clock_reason_required')),
    )
    const user = userEvent.setup()
    await user.click(await press(t('workshop.job.start')))
    await user.click(await press(t('workshop.myTimes.correct')))
    const dialog = await screen.findByRole('dialog', { name: t('workshop.correct.title') })
    await user.click(within(dialog).getByRole('button', { name: t('workshop.correct.submit') }))
    expect(await within(dialog).findByRole('alert')).toHaveTextContent(t('apiRefusal.reasons.service_order_clock_reason_required'))
    // The clock's refusal arrives behind the dialog and is not lost with it.
    await answer.release()
    expect(screen.queryByTestId('workshop-refused')).not.toBeInTheDocument()
    await user.click(within(dialog).getByRole('button', { name: t('common.cancel') }))
    const alert = await theRefusal()
    expect(alert).toHaveTextContent(said(t('workshop.job.start')))
    expect(alert).toHaveTextContent(t('apiRefusal.reasons.service_order_clock_car_not_here'))
    await user.click(await back())
    await today()
    expect(await theRefusal()).toHaveTextContent(said(t('workshop.job.start')))
  })

  it('a change nobody answered is said as unknown there too, and holds the job until it is read again (KAN-1719)', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'], shouldAdvanceTime: true })
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
    const pass = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms))
    const never = () => new Promise(() => {})
    const reading = gate()
    let sent = false
    let connected = false
    phone(
      {
        method: 'GET', match: /\/technician\/jobs\/job-a$/,
        handler: () => (!sent ? job() : connected ? reading.then(() => job({ orderVersion: 8 })) : status(500, {})),
      },
      answers(DONE, () => {
        sent = true
        return never()
      }),
    )
    await user.click(await press(t('workshop.job.done')))
    await user.click(await back())
    await today()
    await pass(REQUEST_LIMIT_MS)
    const alert = await theRefusal()
    expect(alert).toHaveTextContent(said(t('workshop.job.done')))
    expect(alert).toHaveTextContent(t('common.noAnswer.write'))

    // The reading behind it failed too. Opened again, the job is still the one from before.
    connected = true
    await user.click(within(alert).getByRole('button', { name: t('workshop.refused.open') }))
    expect(await press(t('workshop.job.done'))).toBeDisabled()
    await reading.release()
    await waitFor(async () => expect(await press(t('workshop.job.done'))).toBeEnabled())
    // The words stay until he has taken them in.
    await user.click(within(await theRefusal()).getByRole('button', { name: t('serviceOrder.reload') }))
    await waitFor(() => expect(screen.queryByTestId('workshop-refused')).not.toBeInTheDocument())
  })
})
