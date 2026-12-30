// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { cleanup, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../../i18n'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { ALL_ENTITLEMENTS, ALL_GATED_CAPABILITIES, ALL_READABLE_MODULES, installFakeBackend, status, type FakeRequest, type FakeRoute } from '../../../../test/fakeBackend'
import type { ResourceRead, ServiceOrderRead } from '../../../../api/types'
import { ServiceOrderDetailPage } from '../../pages/ServiceOrderDetailPage'
import { HISTORY, JOB_ID, ORDER_ID, order, planning, plannedOnTwoPeople } from '../../test/serviceOrderFixtures'
import { openSection } from '../../test/orderPage'

// KAN-812 (AS1-09): PL3, the planning tab — the drop-off and pick-up with their slots, «fertig
// laut Plan», per job hours sold, hours planned and people; «Einplanen» with the order's car and
// the planner's warnings overruled per warning; the times set with their slot as one fact;
// «Nicht erschienen» offered only once the drop-off time has passed (check 21); the marks of
// section 3.9 in the header; what a change released in the planner, said (check 20).

const t = (key: string, options?: Record<string, unknown>) => i18n.t(key, options)
const ORDER_PATH = new RegExp(`^/service-orders/${ORDER_ID}$`)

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
    readableModules: ALL_READABLE_MODULES,
    writableCapabilities: ALL_GATED_CAPABILITIES,
  }),
}

function resource(id: string, kind: 'person' | 'workplace', label: string, userId: string | null = null): ResourceRead {
  return {
    id, kind, isActive: true, locationId: 'loc-1', locationLabel: 'Aarau', name: kind === 'workplace' ? label : null,
    userId, userLabel: kind === 'person' ? label : null, personActsHere: kind === 'person' ? true : null,
    qualificationIds: [], sortOrder: 0, technicianTypeId: null, workplaceTypeId: null, version: 1,
    workingHours: [], workingHoursValidFrom: null, workingHoursNextFrom: null, createdAt: '2026-01-01T00:00:00Z', updatedAt: '2026-01-01T00:00:00Z',
  } as unknown as ResourceRead
}

const RESOURCES: FakeRoute = {
  method: 'GET',
  match: /\/dealerships\/dealership-1\/planning\/resources$/,
  handler: () => ({
    items: [
      resource('res-sandra', 'person', 'Sandra Keller', 'user-1'),
      resource('res-marco', 'person', 'Marco Bianchi'),
      resource('res-lena', 'person', 'Lena Hofstetter'),
      resource('res-lift', 'workplace', 'Lift 1'),
    ],
  }),
}

function install(current: ServiceOrderRead, extra: FakeRoute[] = []) {
  return installFakeBackend([
    ...extra,
    me,
    RESOURCES,
    { method: 'GET', match: ORDER_PATH, handler: () => current },
    { method: 'GET', match: /\/history$/, handler: () => HISTORY },
  ])
}

function renderPage(search = '?tab=planning') {
  renderWithProviders(
    <Routes>
      <Route path="/aftersales/orders/:id" element={<ServiceOrderDetailPage />} />
    </Routes>,
    { route: `/aftersales/orders/${ORDER_ID}${search}` },
  )
}

describe('the order in the planner (KAN-812, PL3)', () => {
  it('shows the times with their slots and, per job, hours sold, hours planned and the people', async () => {
    install(order({ dropOffAt: '2026-12-01T06:30:00Z', pickUpAt: '2026-12-01T16:30:00Z', planning: plannedOnTwoPeople() }))
    renderPage()

    expect(await screen.findByTestId('planning-drop-off')).toHaveTextContent('01.12.2026 07:30')
    expect(screen.getByTestId('planning-drop-off')).toHaveTextContent(t('serviceOrder.planning.slotReserved', { resources: 'Sandra Keller' }))
    expect(screen.getByTestId('planning-pick-up')).toHaveTextContent('01.12.2026 17:30')
    expect(screen.getByTestId('planning-finish')).toHaveTextContent('01.12.2026 12:00')
    const job = screen.getByTestId(`planning-job-${JOB_ID}`)
    expect(within(job).getByTestId('planning-job-figures')).toHaveTextContent(
      t('serviceOrder.planning.figures', { sold: '0.75 h', planned: '4 h', count: 2 }),
    )
    const booking = within(job).getByTestId('planning-booking-booking-1')
    expect(booking).toHaveTextContent('01.12.2026 08:00–10:00')
    expect(booking).toHaveTextContent('Lift 1, Marco Bianchi, Lena Hofstetter')
    expect(within(booking).getByText(t('serviceOrder.planning.booked'))).toBeInTheDocument()
  })

  // KAN-872: the planner is a screen of its own — parts and the auditor read the order without it.
  it('leads to the planner only a user who reads it', async () => {
    install(order({ planning: plannedOnTwoPeople() }))
    renderPage()
    expect(await screen.findByRole('link', { name: t('serviceOrder.planning.openPlanner') })).toHaveAttribute('href', expect.stringMatching(/^\/planner/))
    cleanup()

    const session = me.handler({} as FakeRequest) as { readableModules: { module: string }[] }
    const readableModules = session.readableModules.map((read) =>
      read.module === 'workshop' ? { ...read, unreadableCapabilities: ['planner', 'planner_resources', 'service_packages'] } : read,
    )
    install(order({ planning: plannedOnTwoPeople() }), [{ ...me, handler: () => ({ ...session, readableModules }) }])
    renderPage()
    expect(await screen.findByTestId(`planning-job-${JOB_ID}`)).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: t('serviceOrder.planning.openPlanner') })).not.toBeInTheDocument()
  })

  // KAN-1274: one hour read «Verkauft 1.00 h · geplant 0.00 h» here and «1 h» on «Positionen».
  it('writes hours as «Positionen» does: «1 h» and «0 h», never two fixed decimals', async () => {
    const unplanned = plannedOnTwoPeople()
    unplanned.jobs = [{ ...unplanned.jobs[0], hoursSold: '1.0000', hoursPlanned: '0.0000', people: 0, bookings: [] }]
    install(order({ planning: unplanned }))
    renderPage()

    const figures = within(await screen.findByTestId(`planning-job-${JOB_ID}`)).getByTestId('planning-job-figures')
    expect(figures).toHaveTextContent(t('serviceOrder.planning.figures', { sold: '1 h', planned: '0 h', count: 0 }))
    expect(figures.textContent).not.toMatch(/\d\.00/)
  })

  it('«neu einplanen» is the planner\'s mark, said with its cause', async () => {
    const marked = plannedOnTwoPeople()
    marked.jobs[0].bookings[0] = { ...marked.jobs[0].bookings[0], replanCause: 'outside_drop_off_pick_up', replanSince: '2026-11-30T10:00:00Z' }
    install(order({ planning: { ...marked, replanCount: 1, pickUpAtRisk: true } }))
    renderPage()

    expect(await screen.findByTestId('replan-banner')).toHaveTextContent(t('serviceOrder.planning.replanBanner', { count: 1 }))
    expect(
      screen.getByText(`${t('serviceOrder.planning.replan')} · ${t('planner.booking.causes.outside_drop_off_pick_up')}`),
    ).toBeInTheDocument()
    expect(screen.getByText(t('serviceOrder.planning.pickUpAtRisk'))).toBeInTheDocument()
  })

  it('names an absent person as the cause of «neu einplanen» (KAN-1874)', async () => {
    const marked = plannedOnTwoPeople()
    marked.jobs[0].bookings[0] = { ...marked.jobs[0].bookings[0], replanCause: 'person_absent', replanSince: '2026-11-30T10:00:00Z' }
    install(order({ planning: { ...marked, replanCount: 1 } }))
    renderPage()

    expect(await screen.findByText(/eine ihrer Personen ist zu dieser Zeit abwesend/)).toBeInTheDocument()
  })

  it('«Einplanen» books the job with the people and the workplace, and overrules a warning per warning', async () => {
    const warning = { code: 'after_pick_up', resourceId: null, againstBookingId: 'slot-2' }
    let sent = 0
    const backend = install(order(), [
      {
        method: 'POST',
        match: /\/jobs\/job-1\/bookings$/,
        handler: () => {
          sent += 1
          return sent === 1
            ? status(422, { error: { code: 'unprocessable_entity', message: 'warns', details: { reason: 'planning_warnings_unconfirmed', warnings: [warning] } } })
            : order({ planning: plannedOnTwoPeople() })
        },
      },
    ])
    const user = userEvent.setup()
    renderPage()

    await user.click(await screen.findByRole('button', { name: t('serviceOrder.planning.book') }))
    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByText(`${t('planner.booking.vehicle')}: Mercedes-Benz GLC · W1KBMRB80MN6DTN3X`)).toBeInTheDocument()
    await user.type(within(dialog).getByLabelText(`${t('planner.fields.from')} – ${t('planner.fields.time')}`, { exact: false }), '08:00')
    await user.type(within(dialog).getByLabelText(`${t('planner.fields.to')} – ${t('planner.fields.time')}`, { exact: false }), '10:00')
    await user.click(within(dialog).getByRole('textbox', { name: (n) => n.startsWith(t('planner.fields.workplace')) }))
    await user.click(await screen.findByRole('option', { name: 'Lift 1' }))
    await user.click(within(dialog).getByRole('button', { name: t('serviceOrder.planning.book') }))

    expect(await within(dialog).findByText(t('planner.warnings.after_pick_up', { resource: '—' }))).toBeInTheDocument()
    await user.click(within(dialog).getByRole('button', { name: t('planner.booking.saveAnyway') }))

    await waitFor(() => expect(backend.calls.filter((c) => c.method === 'POST')).toHaveLength(2))
    const [first, second] = backend.calls.filter((c) => c.method === 'POST')
    expect(first.headers.get('If-Match')).toBe('3')
    expect(first.body).toMatchObject({ workplaceId: 'res-lift', personIds: [], confirmedWarnings: [] })
    expect((first.body as { startsAt: string }).startsAt).toMatch(/T08:00:00\+0[12]:00$/)
    expect(second.body).toMatchObject({ confirmedWarnings: [warning] })
    expect(await screen.findByTestId('planning-booking-booking-1')).toBeInTheDocument()
  })

  it('the drop-off is set with its slot in one step; the slot holds the signed-in user by default', async () => {
    const backend = install(order(), [
      { method: 'PUT', match: /\/appointment\/drop_off$/, handler: () => order({ dropOffAt: '2026-12-01T06:30:00Z', planning: plannedOnTwoPeople() }) },
    ])
    const user = userEvent.setup()
    renderPage()

    await user.click(await screen.findByRole('button', { name: t('serviceOrder.planning.setDropOff') }))
    const dialog = await screen.findByRole('dialog')
    await waitFor(() => expect(within(dialog).getAllByText('Sandra Keller').length).toBeGreaterThan(0))
    await user.type(within(dialog).getByLabelText(t('planner.fields.date'), { exact: false }), '01.12.2026')
    await user.type(within(dialog).getByLabelText(t('planner.fields.time'), { exact: false }), '07:30')
    await user.click(within(dialog).getByRole('button', { name: t('serviceOrder.planning.save') }))

    await waitFor(() => expect(backend.calls.some((c) => c.method === 'PUT')).toBe(true))
    const call = backend.calls.find((c) => c.method === 'PUT')!
    expect(call.body).toEqual({ at: '2026-12-01T07:30:00+01:00', resourceIds: ['res-sandra'], confirmedWarnings: [] })
    expect(call.headers.get('If-Match')).toBe('3')
    expect(await screen.findByTestId('planning-drop-off')).toHaveTextContent('01.12.2026 07:30')
  })

  it('check 21: «Nicht erschienen» is disabled with its reason before the drop-off time', async () => {
    install(order({ noShowRefusal: 'service_order_no_show_too_early', planning: planning({ noShowRefusal: 'service_order_no_show_too_early' }) }))
    const user = userEvent.setup()
    renderPage()

    await user.click(await screen.findByRole('button', { name: t('common.moreActions') }))
    const item = await screen.findByRole('menuitem', { name: (n) => n.startsWith(t('serviceOrder.noShow.action')) })
    expect(item).toBeDisabled()
    expect(screen.getByText(t('serviceOrder.noShow.refusal.service_order_no_show_too_early'))).toBeInTheDocument()
  })

  it('once the drop-off time has passed, «Nicht erschienen» marks the order and says so; it is «verspätet» before', async () => {
    const missed = planning({ late: true, noShowPossible: true, noShowRefusal: null })
    const marked = planning({
      noShow: { id: 'ns-1', missedDropOffAt: '2026-11-27T07:00:00Z', markedAt: '2026-11-27T09:00:00Z', markedBy: 'user-1', markedByLabel: 'Sandra Keller', endedAt: null, endedReason: null },
      noShowRefusal: 'service_order_no_show_already_marked',
    })
    const backend = install(order({ dropOffAt: '2026-11-27T07:00:00Z', noShowRefusal: null, planning: missed }), [
      {
        method: 'POST',
        match: /\/no-show$/,
        handler: () => order({ dropOffAt: '2026-11-27T07:00:00Z', noShowRefusal: 'service_order_no_show_already_marked', planning: marked }),
      },
    ])
    const user = userEvent.setup()
    renderPage()

    expect(await screen.findByText(t('serviceOrder.planning.late'))).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: t('common.moreActions') }))
    await user.click(await screen.findByRole('menuitem', { name: (n) => n.startsWith(t('serviceOrder.noShow.action')) }))
    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByText(t('serviceOrder.noShow.body'))).toBeInTheDocument()
    await user.click(within(dialog).getByRole('button', { name: t('serviceOrder.noShow.submit') }))

    await waitFor(() => expect(backend.calls.some((c) => c.method === 'POST' && c.pathname.endsWith('/no-show'))).toBe(true))
    expect(backend.calls.find((c) => c.method === 'POST')!.headers.get('If-Match')).toBe('3')
    expect(await screen.findByTestId('no-show-banner')).toHaveTextContent('Sandra Keller')
    expect(screen.queryByText(t('serviceOrder.planning.late'))).not.toBeInTheDocument()
  })

  it('check 20: a cancellation that released bookings in the planner says how many', async () => {
    const released = plannedOnTwoPeople()
    released.jobs[0].bookings[0] = { ...released.jobs[0].bookings[0], status: 'released' }
    install(order({ planning: plannedOnTwoPeople() }), [
      { method: 'POST', match: /\/cancel$/, handler: () => order({ state: 'cancelled', planning: released }) },
    ])
    const user = userEvent.setup()
    renderPage()

    await user.click(await screen.findByRole('button', { name: t('common.moreActions') }))
    await user.click(await screen.findByRole('menuitem', { name: t('serviceOrder.actions.cancel') }))
    const dialog = await screen.findByRole('dialog')
    await user.type(within(dialog).getByRole('textbox', { name: (n) => n.startsWith(t('serviceOrder.cancel.reason')) }), 'Verkauft')
    await user.click(within(dialog).getByRole('button', { name: t('serviceOrder.cancel.submit') }))

    expect(await screen.findByTestId('release-notice')).toHaveTextContent(t('serviceOrder.planning.releasedCount', { count: 1 }))
    expect(screen.getByText(t('serviceOrder.planning.released'))).toBeInTheDocument()
  })

  it('check 20: deleting a job counts what the server released and what it kept; the kept work stays in «Planung»', async () => {
    const before = plannedOnTwoPeople()
    before.jobs[0].bookings.push({ ...before.jobs[0].bookings[0], bookingId: 'booking-0', started: true, startsAt: '2026-11-27T07:00:00Z', endsAt: '2026-11-27T09:00:00Z' })
    const after = planning({
      jobs: [],
      detachedBookings: [
        { ...before.jobs[0].bookings[1], status: 'booked' },
        { ...before.jobs[0].bookings[0], status: 'released' },
      ],
    })
    install(order({ planning: before, jobs: order().jobs.map((j) => ({ ...j, answerState: 'draft', answeredAt: null, answeredBy: null })) }), [
      { method: 'DELETE', match: /\/jobs\/job-1$/, handler: () => order({ jobs: [], planning: after }) },
    ])
    const user = userEvent.setup()
    renderPage('')

    await user.click((await screen.findAllByRole('button', { name: t('serviceOrder.jobs.delete') }))[0])
    await user.click(await screen.findByRole('button', { name: t('serviceOrder.positions.confirmDelete') }))

    const notice = await screen.findByTestId('release-notice')
    expect(notice).toHaveTextContent(t('serviceOrder.planning.releasedCount', { count: 1 }))
    expect(notice).toHaveTextContent(t('serviceOrder.planning.keptCount', { count: 1 }))
    expect(await (await openSection(user, 'planning')).findByTestId('planning-detached')).toHaveTextContent(t('serviceOrder.planning.started'))
  })

  it('the history says what an entry did in the planner', async () => {
    installFakeBackend([
      me,
      RESOURCES,
      { method: 'GET', match: ORDER_PATH, handler: () => order() },
      {
        method: 'GET',
        match: /\/history$/,
        handler: () => ({
          items: [
            {
              id: 'h-1', action: 'service_order_appointment_set', actorId: 'user-1', actorLabel: 'Sandra Keller',
              before: { kind: 'pick_up', at: '2026-12-01T16:00:00Z' }, after: { kind: 'pick_up', at: '2026-12-01T14:00:00Z' },
              reason: null, createdAt: '2026-11-28T09:00:00Z',
            },
            {
              id: 'h-2', action: 'service_order_job_answered', actorId: 'user-1', actorLabel: 'Sandra Keller',
              before: { name: 'Jahresservice', answerState: 'accepted' },
              after: { name: 'Jahresservice', answerState: 'declined', bookingsReleased: ['b-1'], bookingsKept: ['b-2'] },
              reason: 'Zu teuer', createdAt: '2026-11-28T09:05:00Z',
            },
          ],
        }),
      },
    ])
    renderPage('?tab=history')

    expect(await screen.findByText(t('serviceOrder.history.actions.service_order_appointment_set'))).toBeInTheDocument()
    expect(
      screen.getByText(t('serviceOrder.history.planning.time', { kind: t('serviceOrder.planning.pickUp'), from: '01.12.2026 17:00', to: '01.12.2026 15:00' })),
    ).toBeInTheDocument()
    expect(screen.getByText(t('serviceOrder.planning.releasedCount', { count: 1 }))).toBeInTheDocument()
    expect(screen.getByText(t('serviceOrder.planning.keptCount', { count: 1 }))).toBeInTheDocument()
  })
})
