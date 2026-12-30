// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { cleanup, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { ALL_ENTITLEMENTS, ALL_GATED_CAPABILITIES, installFakeBackend, status, type FakeRoute } from '../../../test/fakeBackend'
import { PlannerDayPage } from './PlannerDayPage'

// KAN-809 — PL1/PL2/PL4: one day of a location, a row per person and per
// workplace; the booking dialog (change, release) says every refusal in one
// sentence and lets a warning be overruled, saying it is recorded; the block
// dialog; the empty state that says where to set people and workplaces up.
// Every time is Zurich's: 08:00Z on 1 March 2027 is 09:00 there.

const BASE = '^/dealerships/dealership-1'
const PLANNING = `${BASE}/planning`
const DAY = '2027-03-01'

const resource = (id: string, extra: Record<string, unknown>) => ({
  id, kind: 'person', locationId: 'loc-1', locationLabel: 'Hauptsitz', userId: null, userLabel: null,
  personActsHere: true, name: null, workplaceTypeId: null, technicianTypeId: null, qualificationIds: [],
  workingHours: [], workingHoursValidFrom: null, workingHoursNextFrom: null, isActive: true, sortOrder: 0, version: 1, createdAt: '2026-11-25T08:00:00Z', ...extra,
})
const LEA = resource('r-lea', {
  userId: 'u-1', userLabel: 'Lea Meier', technicianTypeId: 'tt-1',
  workingHours: [{ weekday: 1, startsAt: '07:30:00', endsAt: '12:00:00', secondStartsAt: '13:00:00', secondEndsAt: '17:00:00' }],
  workingHoursValidFrom: '2026-01-01',
})
const LIFT = resource('r-lift', { kind: 'workplace', name: 'Bühne 1', workplaceTypeId: 'wt-1' })

const booking = (id: string, extra: Record<string, unknown>) => ({
  id, kind: 'work', status: 'booked', startsAt: '2027-03-01T08:00:00Z', endsAt: '2027-03-01T09:30:00Z',
  resources: [
    { resourceId: 'r-lift', kind: 'workplace', label: 'Bühne 1' },
    { resourceId: 'r-lea', kind: 'person', label: 'Lea Meier' },
  ],
  reference: { type: 'aftersales.order', id: 'o-1', label: 'Auftrag 1001' },
  job: { id: 'j-1', label: 'Jahresservice', additionNumber: null },
  vehicle: { id: 'v-1', label: 'VW Golf ZH 123456' },
  note: null, replan: null, overruledWarnings: [], version: 2, ...extra,
})
const WORK = booking('b-1', {})
const MARKED = booking('b-2', {
  startsAt: '2027-03-01T12:00:00Z', endsAt: '2027-03-01T13:00:00Z',
  resources: [{ resourceId: 'r-lift', kind: 'workplace', label: 'Bühne 1' }],
  reference: { type: 'aftersales.order', id: 'o-2', label: 'Auftrag 1002' }, job: { id: 'j-2', label: 'Bremsen', additionNumber: null },
  replan: { cause: 'blocked', since: '2027-02-28T10:00:00Z', causedByBookingId: 'b-3', causedByResourceId: null },
  overruledWarnings: [{
    code: 'outside_working_hours', resourceId: 'r-lea', againstBookingId: null, change: 'booked',
    bookedStartsAt: '2027-03-01T12:00:00Z', bookedEndsAt: '2027-03-01T13:00:00Z',
    overruledBy: 'u-9', overruledByName: 'Anna Chef', overruledAt: '2027-02-27T09:05:00Z', basis: 'confirmed',
  }, {
    // KAN-814 part 2b: a technician's clock start put him into the plan against a warning.
    code: 'resource_blocked', resourceId: 'r-lift', againstBookingId: 'b-3', change: 'booked',
    bookedStartsAt: '2027-03-01T12:00:00Z', bookedEndsAt: '2027-03-01T13:00:00Z',
    overruledBy: 'u-lea', overruledByName: 'Lea Meier', overruledAt: '2027-03-01T12:07:00Z', basis: 'clock_start',
  }],
})
const BLOCK = booking('b-3', {
  kind: 'block', startsAt: '2027-03-01T11:00:00Z', endsAt: '2027-03-01T15:00:00Z',
  resources: [{ resourceId: 'r-lift', kind: 'workplace', label: 'Bühne 1' }],
  reference: null, job: null, vehicle: null, note: 'Wartung', version: 1,
})

// Lea's hours on the day: 07:30–12:00 and 13:00–17:00 in Zurich.
const LEA_DAY = {
  resourceId: 'r-lea', hoursKnown: true,
  intervals: [
    { startsAt: '2027-03-01T06:30:00Z', endsAt: '2027-03-01T11:00:00Z' },
    { startsAt: '2027-03-01T12:00:00Z', endsAt: '2027-03-01T16:00:00Z' },
  ],
}

function install(options: { people?: unknown[]; resources?: unknown[]; bookings?: unknown[]; grid?: number | null; extra?: FakeRoute[]; betriebsAdmin?: boolean } = {}) {
  return installFakeBackend([
    ...(options.extra ?? []),
    {
      method: 'GET',
      match: /\/auth\/me$/,
      handler: () => ({
        user: { id: 'user-1', firstName: 'Anna', lastName: 'Chef', email: 'anna@example.ch', accessRoles: ['aftersales'] },
        activeDealership: { id: 'dealership-1', legalName: 'Garage Muster AG', status: 'active' },
        memberships: [{ id: 'dealership-1', legalName: 'Garage Muster AG' }],
        entitlements: ALL_ENTITLEMENTS,
        writableCapabilities: ALL_GATED_CAPABILITIES,
        // Anna is the Betrieb's Betriebs-Admin unless a test says otherwise (KAN-987).
        isActiveDealershipManager: options.betriebsAdmin ?? true,
      }),
    },
    { match: new RegExp(`${BASE}/locations$`), handler: () => ({ items: [{ id: 'loc-1', name: 'Hauptsitz', isActive: true }] }) },
    { match: new RegExp(`${PLANNING}/resources$`), handler: () => ({ items: options.resources ?? [LEA, LIFT] }) },
    {
      match: new RegExp(`${PLANNING}/technician-types$`),
      handler: () => ({ items: [{ id: 'tt-1', name: 'Mechatroniker', nameTranslations: { fr: 'Mécatronicien' }, sortOrder: 0, version: 1 }] }),
    },
    {
      match: new RegExp(`${PLANNING}/workplace-types$`),
      handler: () => ({ items: [{ id: 'wt-1', name: 'Hebebühne', nameTranslations: { fr: 'Pont élévateur' }, sortOrder: 0, version: 1 }] }),
    },
    {
      match: new RegExp(`${PLANNING}/day$`),
      handler: () => ({
        date: DAY, locationId: 'loc-1', startsAt: '2027-02-28T23:00:00Z', endsAt: '2027-03-01T23:00:00Z',
        gridMinutes: options.grid === undefined ? 15 : options.grid, people: options.people ?? [LEA_DAY], bookings: options.bookings ?? [WORK, MARKED, BLOCK],
      }),
    },
  ])
}

afterEach(() => cleanup())

const render = () =>
  renderWithProviders(
    <Routes>
      <Route path="/planner" element={<PlannerDayPage />} />
    </Routes>,
    { route: `/planner?date=${DAY}&location=loc-1` },
  )

const itemNamed = (text: string) => screen.findByRole('button', { name: new RegExp(text) })

describe('PlannerDayPage (KAN-809)', () => {
  it('shows the day with a row per person and per workplace, Zurich times, and «neu einplanen» in words', async () => {
    install()
    render()

    const grid = await screen.findByRole('group', { name: /Montag, 1\. März 2027, Hauptsitz/ })
    expect(within(grid).getByText('Lea Meier')).toBeInTheDocument()
    expect(within(grid).getByText('Mechatroniker')).toBeInTheDocument()
    expect(within(grid).getByText('Bühne 1')).toBeInTheDocument()
    expect(within(grid).getByText('Hebebühne')).toBeInTheDocument()
    // 08:00Z is 09:00 in Zurich in winter; the work shows on both its resources' rows.
    expect(within(grid).getAllByRole('button', { name: /Auftrag 1001 · Jahresservice, 09:00 bis 10:30/ })).toHaveLength(2)
    const marked = within(grid).getByRole('button', { name: /Auftrag 1002.*neu einplanen/ })
    expect(within(marked).getByText(i18n.t('planner.replan'))).toBeInTheDocument()
    expect(within(grid).getByRole('button', { name: /Blockiert · Wartung, 12:00 bis 16:00/ })).toBeInTheDocument()
  })

  describe('the hours of the date (KAN-1872)', () => {
    // The hours the resource list carries are today's week: a Monday Lea works, whatever is shown.
    const hatched = async () => {
      const grid = await screen.findByRole('group', { name: /Hauptsitz/ })
      return within(grid).queryAllByRole('img', { name: /^Nicht im Dienst/ }).map((span) => span.getAttribute('aria-label')?.match(/\d.*$/)?.[0])
    }
    const axis = async (hour: string) => within(await screen.findByRole('group', { name: /Hauptsitz/ })).queryByText(hour)

    it('hatches what lies outside them, lunch included, and no workplace', async () => {
      install({ bookings: [] })
      render()
      expect(await hatched()).toEqual(['00:00–07:30', '12:00–13:00', '17:00–24:00'])
    })

    it('hatches the whole day of a person who is off that date', async () => {
      install({ bookings: [], people: [{ resourceId: 'r-lea', hoursKnown: true, intervals: [] }] })
      render()
      expect(await hatched()).toEqual(['00:00–24:00'])
    })

    it('hatches nothing where the hours of that date are unknown', async () => {
      install({ bookings: [], people: [{ resourceId: 'r-lea', hoursKnown: false, intervals: [] }] })
      render()
      expect(await hatched()).toEqual([])
    })

    it('widens the axis to the hours of that date', async () => {
      install({
        bookings: [],
        people: [{ resourceId: 'r-lea', hoursKnown: true, intervals: [{ startsAt: '2027-03-01T04:30:00Z', endsAt: '2027-03-01T20:30:00Z' }] }],
      })
      render()
      expect(await axis('05:00')).toBeInTheDocument()
      expect(await axis('21:00')).toBeInTheDocument()
      expect(await axis('04:00')).toBeNull()
      expect(await hatched()).toEqual(['00:00–05:30', '21:30–24:00'])
    })
  })

  it('a refusal is said in one sentence, in the UI language', async () => {
    const user = userEvent.setup()
    const backend = install({
      extra: [{
        method: 'PATCH',
        match: new RegExp(`${PLANNING}/bookings/b-1$`),
        handler: () => status(409, { error: { code: 'conflict', message: 'Another car stands at the workplace.', details: { reason: 'planning_workplace_taken', bookingIds: ['b-9'], resourceId: 'r-lift' } } }),
      }],
    })
    render()

    await user.click((await screen.findAllByRole('button', { name: /Auftrag 1001/ }))[0])
    const dialog = await screen.findByRole('dialog', { name: i18n.t('planner.booking.title') })
    await user.clear(within(dialog).getByLabelText(new RegExp(`${i18n.t('planner.fields.from')} – ${i18n.t('planner.fields.time')}`)))
    await user.type(within(dialog).getByLabelText(new RegExp(`${i18n.t('planner.fields.from')} – ${i18n.t('planner.fields.time')}`)), '10:00')
    await user.click(within(dialog).getByRole('button', { name: i18n.t('planner.booking.save') }))

    const alert = await within(dialog).findByRole('alert')
    expect(alert).toHaveTextContent(i18n.t('apiRefusal.reasons.planning_workplace_taken'))
    expect(alert).not.toHaveTextContent('Another car')
    const [call] = backend.callsTo(/\/bookings\/b-1$/, 'PATCH')
    expect(call.headers.get('If-Match')).toBe('2')
    expect(call.body).toMatchObject({ startsAt: '2027-03-01T10:00:00+01:00', endsAt: '2027-03-01T10:30:00+01:00', confirmedWarnings: [] })
    expect(alert).toHaveTextContent(i18n.t('planner.booking.refusedTitle'))
  })

  it('a change nobody answered is not called impossible (KAN-1719)', async () => {
    const user = userEvent.setup()
    install({
      extra: [{
        method: 'PATCH',
        match: new RegExp(`${PLANNING}/bookings/b-1$`),
        handler: () => {
          throw new TypeError('Failed to fetch')
        },
      }],
    })
    render()

    await user.click((await screen.findAllByRole('button', { name: /Auftrag 1001/ }))[0])
    const dialog = await screen.findByRole('dialog', { name: i18n.t('planner.booking.title') })
    await user.click(within(dialog).getByRole('button', { name: i18n.t('planner.booking.save') }))

    const alert = await within(dialog).findByRole('alert')
    expect(alert).toHaveTextContent(i18n.t('common.noAnswer.write'))
    expect(alert).not.toHaveTextContent(i18n.t('planner.booking.refusedTitle'))
  })

  it('a warning is listed, can be overruled, says it is recorded, and is sent back exactly as shown', async () => {
    const user = userEvent.setup()
    const shown = { code: 'outside_working_hours', resourceId: 'r-lea', againstBookingId: null }
    let calls = 0
    const backend = install({
      extra: [{
        method: 'PATCH',
        match: new RegExp(`${PLANNING}/bookings/b-1$`),
        handler: () => {
          calls += 1
          return calls === 1
            ? status(422, { error: { code: 'unprocessable_entity', message: 'warns', details: { reason: 'planning_warnings_unconfirmed', codes: ['outside_working_hours'], unconfirmed: [shown], warnings: [shown] } } })
            : { booking: WORK, markedForReplanning: [] }
        },
      }],
    })
    render()

    await user.click((await screen.findAllByRole('button', { name: /Auftrag 1001/ }))[0])
    const dialog = await screen.findByRole('dialog')
    await user.click(within(dialog).getByRole('button', { name: i18n.t('planner.booking.save') }))

    const warning = await within(dialog).findByRole('alert')
    expect(warning).toHaveTextContent(i18n.t('planner.warnings.outside_working_hours', { resource: 'Lea Meier' }))
    expect(warning).toHaveTextContent(i18n.t('planner.booking.warningsNote'))
    await user.click(within(dialog).getByRole('button', { name: i18n.t('planner.booking.saveAnyway') }))

    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    const sent = backend.callsTo(/\/bookings\/b-1$/, 'PATCH')
    expect(sent).toHaveLength(2)
    expect((sent[1].body as { confirmedWarnings: unknown[] }).confirmedWarnings).toEqual([shown])
  })

  it('KAN-1104: names an addition job «Ergänzung n: <label>» on the grid and in the booking dialog', async () => {
    const user = userEvent.setup()
    const addition = booking('b-9', {
      startsAt: '2027-03-01T13:30:00Z', endsAt: '2027-03-01T14:00:00Z',
      resources: [{ resourceId: 'r-lea', kind: 'person', label: 'Lea Meier' }],
      reference: { type: 'aftersales.order', id: 'o-9', label: 'Auftrag 1009' },
      job: { id: 'j-9', label: 'Jahresservice', additionNumber: 2 },
    })
    install({ bookings: [WORK, addition] })
    render()

    const title = i18n.t('planner.booking.additionJob', { number: 2, name: 'Jahresservice' })
    const grid = await screen.findByRole('group', { name: /Montag, 1\. März 2027, Hauptsitz/ })
    expect(within(grid).getByRole('button', { name: new RegExp(`Auftrag 1009 · ${title}, 14:30 bis 15:00`) })).toBeInTheDocument()
    expect(within(grid).getAllByRole('button', { name: /Auftrag 1001 · Jahresservice, 09:00 bis 10:30/ })).toHaveLength(2)

    await user.click(await itemNamed('Auftrag 1009'))
    const dialog = await screen.findByRole('dialog')
    expect(dialog).toHaveTextContent(`${i18n.t('planner.booking.job')}: ${title}`)
  })

  it('an overruled warning on a booking is shown with the name and the time, and the cause of «neu einplanen»', async () => {
    const user = userEvent.setup()
    install()
    render()

    await user.click(await itemNamed('Auftrag 1002'))
    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByText(i18n.t('planner.booking.overruled', {
      warning: i18n.t('planner.warnings.outside_working_hours', { resource: 'Lea Meier' }),
      name: 'Anna Chef',
      at: '27.02.2027 10:05',
    }))).toBeInTheDocument()
    // KAN-814 part 2b: a warning overruled by a clock start says so, with the technician's name.
    const byClock = within(dialog).getByText(new RegExp(`Lea Meier, 01.03.2027 13:07$`))
    expect(byClock.textContent?.startsWith(i18n.t('planner.booking.overruledByClockStart', {
      warning: '', name: '', at: '',
    }).split(':')[0])).toBe(true)
    expect(within(dialog).getByText(new RegExp(i18n.t('planner.booking.causes.blocked')))).toBeInTheDocument()
  })

  it('a booking is released after a confirmation, with If-Match', async () => {
    const user = userEvent.setup()
    const backend = install({
      extra: [{ method: 'POST', match: new RegExp(`${PLANNING}/bookings/b-1/release$`), handler: () => ({ ...WORK, status: 'released', version: 3 }) }],
    })
    render()

    await user.click((await screen.findAllByRole('button', { name: /Auftrag 1001/ }))[0])
    const dialog = await screen.findByRole('dialog')
    await user.click(within(dialog).getByRole('button', { name: i18n.t('planner.booking.release') }))
    expect(backend.callsTo(/\/release$/, 'POST')).toHaveLength(0)
    await user.click(within(dialog).getByRole('button', { name: i18n.t('planner.booking.releaseConfirmButton') }))

    await waitFor(() => expect(backend.callsTo(/\/release$/, 'POST')).toHaveLength(1))
    expect(backend.callsTo(/\/release$/, 'POST')[0].headers.get('If-Match')).toBe('2')
  })

  it('a block is made with an optional note and says how many bookings it marked', async () => {
    const user = userEvent.setup()
    const backend = install({
      extra: [{ method: 'POST', match: new RegExp(`${PLANNING}/blocks$`), handler: () => ({ booking: BLOCK, markedForReplanning: [MARKED] }) }],
    })
    render()

    await user.click(await screen.findByRole('button', { name: i18n.t('planner.blockResource') }))
    const dialog = await screen.findByRole('dialog', { name: i18n.t('planner.block.title') })
    await user.click(within(dialog).getByRole('button', { name: i18n.t('planner.block.submit') }))
    expect(within(dialog).getByText(i18n.t('planner.booking.needsResource'))).toBeInTheDocument()
    expect(backend.callsTo(/\/blocks$/, 'POST')).toHaveLength(0)

    await user.click(within(dialog).getByRole('textbox', { name: i18n.t('planner.fields.workplaces') }))
    await user.click(await screen.findByRole('option', { name: 'Bühne 1' }))
    await user.click(within(dialog).getByRole('button', { name: i18n.t('planner.block.submit') }))

    await waitFor(() => expect(backend.callsTo(/\/blocks$/, 'POST')).toHaveLength(1))
    const [call] = backend.callsTo(/\/blocks$/, 'POST')
    expect(call.body).toEqual({ resourceIds: ['r-lift'], startsAt: '2027-03-01T07:00:00+01:00', endsAt: '2027-03-01T18:00:00+01:00', note: null })
    expect(call.headers.get('Idempotency-Key')).toBeTruthy()
    expect(await screen.findByText(i18n.t('planner.block.marked', { count: 1 }))).toBeInTheDocument()
  })

  it('a location without a workplace says so and where to set it up', async () => {
    install({ resources: [LEA], bookings: [] })
    render()

    expect(await screen.findByText(i18n.t('planner.setup.noWorkplace'))).toBeInTheDocument()
    expect(screen.getByText(i18n.t('planner.setup.where'))).toBeInTheDocument()
    expect(screen.getByRole('link', { name: i18n.t('planner.setup.open') })).toHaveAttribute('href', '/administration/workshop/planner-resources')
  })

  it('a deactivated resource keeps a row while it holds a booking of the day, and is not offered for a new one', async () => {
    const user = userEvent.setup()
    const gone = resource('r-old', { kind: 'workplace', name: 'Bühne alt', workplaceTypeId: 'wt-1', isActive: false })
    const idle = resource('r-idle', { kind: 'workplace', name: 'Bühne leer', isActive: false })
    const stranded = booking('b-9', {
      resources: [{ resourceId: 'r-old', kind: 'workplace', label: 'Bühne alt' }],
      replan: { cause: 'resource_deactivated', since: '2027-02-28T10:00:00Z', causedByBookingId: null, causedByResourceId: 'r-old' },
    })
    install({ resources: [LEA, LIFT, gone, idle], bookings: [stranded] })
    render()

    const grid = await screen.findByRole('group', { name: /Hauptsitz/ })
    expect(within(grid).getByText('Bühne alt')).toBeInTheDocument()
    expect(within(grid).getByText(`${i18n.t('planner.inactive')} · Hebebühne`)).toBeInTheDocument()
    expect(within(grid).queryByText('Bühne leer')).not.toBeInTheDocument()
    await user.click(within(grid).getByRole('button', { name: /^Bühne alt – .*neu einplanen/ }))
    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByText(new RegExp(i18n.t('planner.booking.causes.resource_deactivated')))).toBeInTheDocument()
    // Its own deactivated workplace stays visible, named as no longer bookable; only active ones are offered.
    expect(within(dialog).getByDisplayValue(i18n.t('planner.booking.notBookable', { name: 'Bühne alt' }))).toBeInTheDocument()
    await user.click(within(dialog).getByRole('textbox', { name: i18n.t('planner.fields.workplace') }))
    expect(await screen.findByRole('option', { name: 'Bühne 1' })).toBeInTheDocument()
    expect(screen.queryByRole('option', { name: 'Bühne leer' })).not.toBeInTheDocument()
    await user.keyboard('{Escape}')
    await user.click(screen.getByRole('button', { name: i18n.t('planner.booking.cancel') }))
    // The block dialog offers active resources only.
    await user.click(screen.getByRole('button', { name: i18n.t('planner.blockResource') }))
    const block = await screen.findByRole('dialog', { name: i18n.t('planner.block.title') })
    await user.click(within(block).getByRole('textbox', { name: i18n.t('planner.fields.workplaces') }))
    expect(await screen.findByRole('option', { name: 'Bühne 1' })).toBeInTheDocument()
    expect(screen.queryByRole('option', { name: /Bühne alt/ })).not.toBeInTheDocument()
  })

  it('a slot moves by its start only: its end is O7 and the server sets it', async () => {
    const user = userEvent.setup()
    const slot = booking('b-7', {
      kind: 'drop_off', startsAt: '2027-03-01T07:00:00Z', endsAt: '2027-03-01T07:30:00Z',
      resources: [{ resourceId: 'r-lea', kind: 'person', label: 'Lea Meier' }], job: null, vehicle: null,
    })
    const backend = install({
      bookings: [slot],
      extra: [{ method: 'PATCH', match: new RegExp(`${PLANNING}/bookings/b-7$`), handler: () => ({ booking: slot, markedForReplanning: [] }) }],
    })
    render()

    await user.click(await screen.findByRole('button', { name: /Lea Meier – Annahme/ }))
    const dialog = await screen.findByRole('dialog')
    const toTime = within(dialog).getByLabelText(new RegExp(`${i18n.t('planner.fields.to')} – ${i18n.t('planner.fields.time')}`))
    expect(toTime).toHaveAttribute('readonly')
    expect(within(dialog).getByText(i18n.t('planner.booking.slotLength'))).toBeInTheDocument()
    const fromTime = within(dialog).getByLabelText(new RegExp(`${i18n.t('planner.fields.from')} – ${i18n.t('planner.fields.time')}`))
    expect(toTime).toHaveValue('08:30')
    await user.clear(fromTime)
    await user.type(fromTime, '09:00{Enter}')
    // KAN-846: the shown end follows the start by the slot's length — never an end before the start.
    expect(toTime).toHaveValue('09:30')
    await user.click(within(dialog).getByRole('button', { name: i18n.t('planner.booking.save') }))

    await waitFor(() => expect(backend.callsTo(/\/bookings\/b-7$/, 'PATCH')).toHaveLength(1))
    const body = backend.callsTo(/\/bookings\/b-7$/, 'PATCH')[0].body as Record<string, unknown>
    expect(body.startsAt).toBe('2027-03-01T09:00:00+01:00')
    expect(body).not.toHaveProperty('endsAt')
  })

  it('a held resource moved to another location is named for that, not as no longer bookable (KAN-846)', async () => {
    const user = userEvent.setup()
    const moved = resource('r-moved', { kind: 'workplace', name: 'Bühne Nord', workplaceTypeId: 'wt-1', locationId: 'loc-2', locationLabel: 'Filiale Nord' })
    const gone = resource('r-old', { userId: 'u-2', userLabel: 'Max Alt', isActive: false })
    const held = booking('b-8', {
      resources: [
        { resourceId: 'r-lea', kind: 'person', label: 'Lea Meier' },
        { resourceId: 'r-moved', kind: 'workplace', label: 'Bühne Nord' },
        { resourceId: 'r-old', kind: 'person', label: 'Max Alt' },
      ],
      replan: { cause: 'resource_moved', since: '2027-02-28T10:00:00Z', causedByBookingId: null, causedByResourceId: 'r-moved' },
    })
    install({
      bookings: [held],
      extra: [{
        method: 'GET',
        match: new RegExp(`${PLANNING}/resources$`),
        // This location's list (the page) holds neither; the Betrieb's (the dialog) holds both.
        handler: (req) => ({ items: req.url.searchParams.get('locationId') ? [LEA, LIFT] : [LEA, LIFT, moved, gone] }),
      }],
    })
    render()

    await user.click(await screen.findByRole('button', { name: /^Lea Meier – .*neu einplanen/ }))
    const dialog = await screen.findByRole('dialog')
    expect(await within(dialog).findByDisplayValue(i18n.t('planner.booking.otherLocation', { name: 'Bühne Nord' }))).toBeInTheDocument()
    expect(within(dialog).queryByDisplayValue(i18n.t('planner.booking.notBookable', { name: 'Bühne Nord' }))).not.toBeInTheDocument()
    // A deactivated one, read from the same list, stays «nicht mehr buchbar».
    await user.click(within(dialog).getByRole('textbox', { name: i18n.t('planner.fields.people') }))
    expect(await screen.findByRole('option', { name: i18n.t('planner.booking.notBookable', { name: 'Max Alt' }) })).toBeInTheDocument()
  })

  it('a booking on an absent person says so as cause and as overruled warning, never why he is away (KAN-1874)', async () => {
    const user = userEvent.setup()
    install({
      bookings: [
        booking('b-9', {
          replan: { cause: 'person_absent', since: '2027-02-28T10:00:00Z', causedByBookingId: null, causedByResourceId: 'r-lea' },
          overruledWarnings: [{
            code: 'person_absent', resourceId: 'r-lea', againstBookingId: null, change: 'booked',
            bookedStartsAt: '2027-03-01T08:00:00Z', bookedEndsAt: '2027-03-01T09:30:00Z', overruledBy: 'u-9',
            overruledByName: 'Anna Chef', overruledAt: '2027-02-27T09:05:00Z', basis: 'confirmed',
          }],
        }),
      ],
    })
    render()

    await user.click(await screen.findByRole('button', { name: /^Lea Meier – .*neu einplanen/ }))
    const dialog = await screen.findByRole('dialog')
    expect(dialog).toHaveTextContent(/Neu einplanen seit .*: eine ihrer Personen ist zu dieser Zeit abwesend\./)
    expect(dialog).toHaveTextContent('Trotz Warnung gebucht: Lea Meier ist zu dieser Zeit abwesend.')
  })

  it('a location without a person says so and where to set it up', async () => {
    install({ resources: [LIFT], bookings: [] })
    render()

    expect(await screen.findByText(i18n.t('planner.setup.noPerson'))).toBeInTheDocument()
    expect(screen.getByText(i18n.t('planner.setup.where'))).toBeInTheDocument()
  })

  it('works without the mouse: Tab reaches a booking, Enter opens it, Escape closes it', async () => {
    const user = userEvent.setup()
    install()
    render()

    await screen.findByRole('group', { name: /Hauptsitz/ })
    const first = screen.getAllByRole('button', { name: /Auftrag 1001/ })[0]
    // From the top of the page, Tab walks the header, the day navigation and the location to the grid.
    ;(document.activeElement as HTMLElement | null)?.blur()
    for (let i = 0; i < 25 && document.activeElement !== first; i += 1) await user.tab()
    expect(first).toHaveFocus()
    await user.keyboard('{Enter}')
    expect(await screen.findByRole('dialog', { name: i18n.t('planner.booking.title') })).toBeInTheDocument()
    await user.keyboard('{Escape}')
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
  })

  it('a cleared date or time is said in a sentence, and nothing is sent', async () => {
    const user = userEvent.setup()
    const backend = install()
    render()

    await user.click((await screen.findAllByRole('button', { name: /Auftrag 1001/ }))[0])
    const dialog = await screen.findByRole('dialog')
    await user.clear(within(dialog).getByLabelText(new RegExp(`${i18n.t('planner.fields.to')} – ${i18n.t('planner.fields.time')}`)))
    await user.click(within(dialog).getByRole('button', { name: i18n.t('planner.booking.save') }))

    expect(within(dialog).getByText(i18n.t('planner.booking.timeRequired'))).toBeInTheDocument()
    expect(backend.callsTo(/\/bookings\//, 'PATCH')).toHaveLength(0)
  })

  it('a booking on two resources names the row in each of its accessible names', async () => {
    install()
    render()

    expect(await screen.findByRole('button', { name: /^Lea Meier – Arbeit: Auftrag 1001/ })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /^Bühne 1 – Arbeit: Auftrag 1001/ })).toBeInTheDocument()
  })

  it('a location with nobody and nothing says so, and the grid not set says where to set it', async () => {
    install({ resources: [], bookings: [], grid: null })
    render()

    expect(await screen.findByText(i18n.t('planner.setup.nothing'))).toBeInTheDocument()
    expect(await screen.findByText(i18n.t('planner.gridNotSet'))).toBeInTheDocument()
    expect(screen.getByRole('link', { name: i18n.t('planner.openSettings') })).toHaveAttribute('href', '/administration/advanced/base-values')
    expect(screen.queryByRole('group', { name: /Hauptsitz/ })).not.toBeInTheDocument()
  })

  // KAN-987 (Anto, 2026-12-15, option B): without the Betriebs-Admin flag the two links into
  // Verwaltung are not rendered — the texts that say what is missing stay.
  it('without the Betriebs-Admin flag the texts stay and neither link into Verwaltung is rendered', async () => {
    install({ resources: [], bookings: [], grid: null, betriebsAdmin: false })
    render()

    expect(await screen.findByText(i18n.t('planner.setup.nothing'))).toBeInTheDocument()
    expect(await screen.findByText(i18n.t('planner.gridNotSet'))).toBeInTheDocument()
    expect(screen.getByText(i18n.t('planner.setup.where'))).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: i18n.t('planner.setup.open') })).not.toBeInTheDocument()
    expect(screen.queryByRole('link', { name: i18n.t('planner.openSettings') })).not.toBeInTheDocument()
    expect(document.querySelector('a[href^="/administration"]')).toBeNull()
  })

  it('the Betriebs-Admin gets both links into Verwaltung', async () => {
    install({ resources: [], bookings: [], grid: null })
    render()

    expect(await screen.findByRole('link', { name: i18n.t('planner.setup.open') })).toHaveAttribute('href', '/administration/workshop/planner-resources')
    expect(screen.getByRole('link', { name: i18n.t('planner.openSettings') })).toHaveAttribute('href', '/administration/advanced/base-values')
  })

  // KAN-950: «Ressource blockieren» was disabled without a word (E2E 2026-12-03).
  it('a disabled «Ressource blockieren» says why: nothing set up at this location', async () => {
    install({ resources: [], bookings: [] })
    render()

    const reason = i18n.t('planner.blockDisabled.nothing')
    const blockButton = () => screen.getByRole('button', { name: i18n.t('planner.blockResource') })
    await waitFor(() => expect(blockButton()).toHaveAccessibleDescription(reason))
    const button = blockButton()
    expect(button).toBeDisabled()
    await userEvent.setup().hover(button.parentElement!)
    expect(await screen.findByRole('tooltip')).toHaveTextContent(reason)
  })

  it('a disabled «Ressource blockieren» says why: no active location', async () => {
    install({ extra: [{ match: new RegExp(`${BASE}/locations$`), handler: () => ({ items: [] }) }] })
    render()

    const blockButton = () => screen.getByRole('button', { name: i18n.t('planner.blockResource') })
    await waitFor(() => expect(blockButton()).toHaveAccessibleDescription(i18n.t('planner.blockDisabled.noLocation')))
    expect(blockButton()).toBeDisabled()
  })

  it('an enabled «Ressource blockieren» carries no reason', async () => {
    install()
    render()

    const button = await screen.findByRole('button', { name: i18n.t('planner.blockResource') })
    await waitFor(() => expect(button).toBeEnabled())
    expect(button).not.toHaveAccessibleDescription()
  })

  it.each(['fr', 'it', 'en'])('speaks %s: the day, the rows, the types and a refusal', async (language) => {
    await i18n.changeLanguage(language)
    try {
      install()
      render()
      const grid = await screen.findByRole('group', { name: new RegExp(i18n.t('planner.grid.aria', { day: '.*', location: 'Hauptsitz' })) })
      expect(within(grid).getByText(i18n.t('planner.groups.people'))).toBeInTheDocument()
      expect(within(grid).getByText(i18n.t('planner.groups.workplaces'))).toBeInTheDocument()
      if (language === 'fr') {
        expect(within(grid).getByText('Mécatronicien')).toBeInTheDocument()
        expect(within(grid).getByText('Pont élévateur')).toBeInTheDocument()
      }
      expect(screen.getByRole('button', { name: i18n.t('planner.blockResource') })).toBeInTheDocument()
    } finally {
      await i18n.changeLanguage('de')
    }
  })
})
