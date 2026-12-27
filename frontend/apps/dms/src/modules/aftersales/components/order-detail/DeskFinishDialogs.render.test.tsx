// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../../i18n'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { ALL_ENTITLEMENTS, ALL_GATED_CAPABILITIES, installFakeBackend, status, type FakeRoute } from '../../../../test/fakeBackend'
import type { OrderClockRead, ServiceOrderRead } from '../../../../api/types'
import { ServiceOrderDetailPage } from '../../pages/ServiceOrderDetailPage'
import { zurichDateTime, zurichInstant, zurichToday } from '../../../planning'
import { HISTORY, JOB_ID, LABOUR_BY_TIME, ORDER_ID, order } from '../../test/serviceOrderFixtures'

// KAN-1005 (ruling 211; slice 1 tables 3.3 and 3.5; checks 50 and 51): D3 «Arbeit & Zeit» — the
// desk finishes for a technician. «Erledigt für …» marks an open labour position done for a named
// technician with a reason (If-Match, asked once more while somebody else is clocked); «Zeit
// nachtragen» adds worked time for him; the position says who it is done for, who recorded it,
// when and why, and an added clock says who added it.

const t = (key: string, options?: Record<string, unknown>) => i18n.t(key, options)
const DAY = zurichToday()
const at = (time: string) => zurichInstant(DAY, time)
const DONE_FOR_PATH = new RegExp(`^/service-orders/${ORDER_ID}/positions/${LABOUR_BY_TIME.id}/done-for$`)
const CLOCKS_PATH = new RegExp(`^/service-orders/${ORDER_ID}/clocks$`)
const TECHNICIANS = { items: [{ id: 'user-marco', label: 'Marco Mechaniker' }, { id: 'user-lea', label: 'Lea Technik' }] }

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

function withPosition(current: ServiceOrderRead, overrides: Partial<typeof LABOUR_BY_TIME>): ServiceOrderRead {
  return {
    ...current,
    jobs: current.jobs.map((job) => ({
      ...job,
      positions: job.positions.map((p) => (p.id === LABOUR_BY_TIME.id ? { ...p, ...overrides } : p)),
    })),
  }
}

const DONE_FOR = {
  state: 'done' as const, doneAt: at('15:00'), doneBy: 'user-marco', doneByLabel: 'Marco Mechaniker',
  doneRecordedByLabel: 'Sandra Keller', doneReason: 'Ging nach Hause, ohne «Fertig» zu tippen',
}

const ADDED: OrderClockRead = {
  id: 'clock-added', serviceOrderId: ORDER_ID, orderNumber: 'WA-2026-0406', jobId: JOB_ID, jobName: 'Jahresservice Flotte', jobAdditionNumber: null,
  positionId: LABOUR_BY_TIME.id, positionText: LABOUR_BY_TIME.text, userId: 'user-marco', userLabel: 'Marco Mechaniker',
  startedAt: at('09:00'), stoppedAt: at('10:30'), stopCause: 'added_at_desk', clockedMinutes: '90.00', countedMinutes: '90.00',
  countedTimeFactor: null, corrections: [], recordedByLabel: 'Sandra Keller', recordedAt: at('16:00'),
  recordedReason: 'Hat vergessen zu stempeln',
}

function install(current: ServiceOrderRead, { writable = ALL_GATED_CAPABILITIES, clocks = [] as OrderClockRead[], doneFor }: {
  writable?: string[]; clocks?: OrderClockRead[]; doneFor?: FakeRoute['handler']
} = {}) {
  return installFakeBackend([
    session(writable),
    { method: 'GET', match: new RegExp(`^/service-orders/${ORDER_ID}$`), handler: () => current },
    { method: 'GET', match: CLOCKS_PATH, handler: () => clocks },
    { method: 'POST', match: CLOCKS_PATH, handler: () => ADDED },
    { method: 'GET', match: /\/history$/, handler: () => HISTORY },
    { match: /^\/contacts\/advisor-options$/, handler: () => TECHNICIANS },
    { method: 'POST', match: DONE_FOR_PATH, handler: doneFor ?? (() => withPosition(current, DONE_FOR)) },
  ])
}

function renderTab() {
  renderWithProviders(
    <Routes>
      <Route path="/aftersales/orders/:id" element={<ServiceOrderDetailPage />} />
    </Routes>,
    { route: `/aftersales/orders/${ORDER_ID}?tab=work` },
  )
}

async function pick(dialog: HTMLElement, label: string, option: string) {
  const user = userEvent.setup()
  await user.click(within(dialog).getByRole('textbox', { name: (n) => n.startsWith(label) }))
  await user.click(await screen.findByRole('option', { name: option }))
}

describe('D3 «Arbeit & Zeit»: the desk finishes for a technician (KAN-1005, ruling 211)', () => {
  it('check 50: «Erledigt für …» asks for the technician and a reason, then sends them under If-Match', async () => {
    const user = userEvent.setup()
    const backend = install(order())
    renderTab()
    const position = await screen.findByTestId('work-time-position')
    expect(within(position).getByTestId('work-time-done')).toHaveTextContent(t('serviceOrder.workTime.open'))

    await user.click(within(position).getByRole('button', { name: t('serviceOrder.workTime.doneForAction') }))
    const dialog = await screen.findByRole('dialog', { name: t('serviceOrder.workTime.doneForDialog.title') })
    await user.click(within(dialog).getByRole('button', { name: t('serviceOrder.workTime.doneForDialog.submit') }))
    expect(await within(dialog).findByText(t('serviceOrder.workTime.doneForDialog.technicianMissing'))).toBeInTheDocument()
    expect(within(dialog).getByText(t('serviceOrder.workTime.doneForDialog.reasonMissing'))).toBeInTheDocument()
    expect(backend.callsTo(DONE_FOR_PATH, 'POST')).toHaveLength(0)

    await pick(dialog, t('serviceOrder.workTime.doneForDialog.technician'), 'Marco Mechaniker')
    await user.type(within(dialog).getByRole('textbox', { name: (n) => n.startsWith(t('serviceOrder.workTime.doneForDialog.reason')) }), 'Vergessen')
    await user.click(within(dialog).getByRole('button', { name: t('serviceOrder.workTime.doneForDialog.submit') }))

    await waitFor(() => expect(backend.callsTo(DONE_FOR_PATH, 'POST')).toHaveLength(1))
    const [call] = backend.callsTo(DONE_FOR_PATH, 'POST')
    expect(call.body).toEqual({ userId: 'user-marco', reason: 'Vergessen', confirmWhileClocked: false })
    expect(call.headers.get('If-Match')).toBe(String(order().version))
  })

  it('check 50: somebody else still clocked is named, and the second send confirms', async () => {
    const user = userEvent.setup()
    let calls = 0
    const backend = install(order(), {
      doneFor: () => {
        calls += 1
        if (calls === 1) {
          return status(409, { error: { code: 'conflict', message: 'x', details: { reason: 'service_order_position_colleague_clocked',
            people: [{ userId: 'user-lea', label: 'Lea Technik' }] } } })
        }
        return withPosition(order(), DONE_FOR)
      },
    })
    renderTab()
    const position = await screen.findByTestId('work-time-position')
    await user.click(within(position).getByRole('button', { name: t('serviceOrder.workTime.doneForAction') }))
    const dialog = await screen.findByRole('dialog', { name: t('serviceOrder.workTime.doneForDialog.title') })
    await pick(dialog, t('serviceOrder.workTime.doneForDialog.technician'), 'Marco Mechaniker')
    await user.type(within(dialog).getByRole('textbox', { name: (n) => n.startsWith(t('serviceOrder.workTime.doneForDialog.reason')) }), 'Vergessen')
    await user.click(within(dialog).getByRole('button', { name: t('serviceOrder.workTime.doneForDialog.submit') }))

    expect(await within(dialog).findByTestId('done-for-confirm')).toHaveTextContent('Lea Technik')
    await user.click(within(dialog).getByRole('button', { name: t('serviceOrder.workTime.doneForDialog.submit') }))
    await waitFor(() => expect(backend.callsTo(DONE_FOR_PATH, 'POST')).toHaveLength(2))
    expect(backend.callsTo(DONE_FOR_PATH, 'POST')[1].body).toMatchObject({ confirmWhileClocked: true })
  })

  it('check 50: a position done for him shows his name, who recorded it, when and why — and offers no «Erledigt für» again', async () => {
    install(withPosition(order(), DONE_FOR))
    renderTab()
    const position = await screen.findByTestId('work-time-position')
    const line = within(position).getByTestId('work-time-done')
    expect(line).toHaveTextContent(
      t('serviceOrder.workTime.doneFor', { by: 'Marco Mechaniker', recordedBy: 'Sandra Keller', at: zurichDateTime(at('15:00')) }),
    )
    expect(line).toHaveTextContent('Ging nach Hause, ohne «Fertig» zu tippen')
    expect(within(position).queryByRole('button', { name: t('serviceOrder.workTime.doneForAction') })).toBeNull()
    expect(within(position).getByRole('button', { name: t('serviceOrder.workTime.addTime') })).toBeEnabled()
  })

  it('check 51: «Zeit nachtragen» sends the technician, the times in Zurich and the reason; the clock says who added it', async () => {
    const user = userEvent.setup()
    const backend = install(order())
    renderTab()
    const position = await screen.findByTestId('work-time-position')
    await user.click(within(position).getByRole('button', { name: t('serviceOrder.workTime.addTime') }))
    const dialog = await screen.findByRole('dialog', { name: t('serviceOrder.workTime.addTimeDialog.title') })
    await user.click(within(dialog).getByRole('button', { name: t('serviceOrder.workTime.addTimeDialog.submit') }))
    expect(await within(dialog).findByText(t('serviceOrder.workTime.addTimeDialog.reasonMissing'))).toBeInTheDocument()
    expect(backend.callsTo(CLOCKS_PATH, 'POST')).toHaveLength(0)

    await pick(dialog, t('serviceOrder.workTime.addTimeDialog.technician'), 'Marco Mechaniker')
    await user.type(within(dialog).getByLabelText(new RegExp(`^${t('serviceOrder.workTime.addTimeDialog.start')}`)), '09:00')
    await user.type(within(dialog).getByLabelText(new RegExp(`^${t('serviceOrder.workTime.addTimeDialog.end')}`)), '10:30')
    await user.type(within(dialog).getByRole('textbox', { name: (n) => n.startsWith(t('serviceOrder.workTime.addTimeDialog.reason')) }), 'Hat vergessen zu stempeln')
    await user.click(within(dialog).getByRole('button', { name: t('serviceOrder.workTime.addTimeDialog.submit') }))

    await waitFor(() => expect(backend.callsTo(CLOCKS_PATH, 'POST')).toHaveLength(1))
    expect(backend.callsTo(CLOCKS_PATH, 'POST')[0].body).toEqual({
      positionId: LABOUR_BY_TIME.id, userId: 'user-marco', startedAt: at('09:00'), stoppedAt: at('10:30'),
      reason: 'Hat vergessen zu stempeln',
    })
  })

  it('KAN-1653: date, start and end each say at themselves that they are missing, and only the empty one', async () => {
    const user = userEvent.setup()
    const backend = install(order())
    renderTab()
    const position = await screen.findByTestId('work-time-position')
    await user.click(within(position).getByRole('button', { name: t('serviceOrder.workTime.addTime') }))
    const dialog = await screen.findByRole('dialog', { name: t('serviceOrder.workTime.addTimeDialog.title') })
    const field = (key: string) => within(dialog).getByLabelText(new RegExp(`^${t(`serviceOrder.workTime.addTimeDialog.${key}`)}`))
    const marked = () => ['date', 'start', 'end'].filter((key) => field(key).getAttribute('aria-invalid') === 'true')
    const submit = () => user.click(within(dialog).getByRole('button', { name: t('serviceOrder.workTime.addTimeDialog.submit') }))

    // The date is today's from the start.
    await user.type(field('start'), '09:00')
    await submit()
    expect(marked()).toEqual(['end'])
    expect(field('end')).toHaveAccessibleDescription(t('serviceOrder.workTime.addTimeDialog.endMissing'))

    await user.type(field('end'), '10:30')
    await user.clear(field('start'))
    await submit()
    expect(marked()).toEqual(['start'])
    expect(field('start')).toHaveAccessibleDescription(t('serviceOrder.workTime.addTimeDialog.startMissing'))

    await user.type(field('start'), '09:00')
    await user.clear(field('date'))
    await submit()
    expect(marked()).toEqual(['date'])
    expect(field('date')).toHaveAccessibleDescription(t('serviceOrder.workTime.addTimeDialog.dateMissing'))
    expect(backend.callsTo(CLOCKS_PATH, 'POST')).toHaveLength(0)
  })

  it('check 51: an added clock shows who added it, when and why', async () => {
    install(order(), { clocks: [ADDED] })
    renderTab()
    const added = await screen.findByTestId('work-time-added')
    expect(added).toHaveTextContent(t('serviceOrder.workTime.added', { by: 'Sandra Keller', at: zurichDateTime(at('16:00')) }))
    expect(added).toHaveTextContent('Hat vergessen zu stempeln')
  })

  it('offers neither action to a role that may not write', async () => {
    install(order(), { writable: [] })
    renderTab()
    const position = await screen.findByTestId('work-time-position')
    expect(within(position).queryByRole('button', { name: t('serviceOrder.workTime.doneForAction') })).toBeNull()
    expect(within(position).queryByRole('button', { name: t('serviceOrder.workTime.addTime') })).toBeNull()
  })

  it('shows both disabled on an order ready for billing (ADR-061: the state, with its reason)', async () => {
    install(order({ state: 'ready_for_billing' }))
    renderTab()
    const position = await screen.findByTestId('work-time-position')
    expect(within(position).getByRole('button', { name: t('serviceOrder.workTime.doneForAction') })).toBeDisabled()
    expect(within(position).getByRole('button', { name: t('serviceOrder.workTime.addTime') })).toBeDisabled()
  })

  // KAN-1333: both opened with the technician list unfolded over the fields below it.
  it.each([
    ['doneForAction', 'doneForDialog'],
    ['addTime', 'addTimeDialog'],
  ])('KAN-1333: «%s» opens on the technician field with its list closed; a click still opens it', async (action, dialogKey) => {
    const user = userEvent.setup()
    install(order())
    renderTab()
    const position = await screen.findByTestId('work-time-position')
    await user.click(within(position).getByRole('button', { name: t(`serviceOrder.workTime.${action}`) }))
    const dialog = await screen.findByRole('dialog', { name: t(`serviceOrder.workTime.${dialogKey}.title`) })
    const technician = within(dialog).getByRole('textbox', { name: (n) => n.startsWith(t(`serviceOrder.workTime.${dialogKey}.technician`)) })
    await waitFor(() => expect(technician).toHaveFocus())
    // Past the dialog's second focus pass.
    await new Promise((resolve) => setTimeout(resolve, 20))
    expect(technician).toHaveFocus()
    expect(technician).not.toHaveAttribute('aria-expanded', 'true')
    expect(screen.queryByRole('option')).not.toBeInTheDocument()

    await user.click(technician)
    expect(await screen.findByRole('option', { name: 'Marco Mechaniker' })).toBeInTheDocument()
  })
})
