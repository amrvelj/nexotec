// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Route, Routes } from 'react-router-dom'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { QueryClient } from '@tanstack/react-query'
import { retryUnlessRefused } from '../../../shared/refusal'
import { ALL_ENTITLEMENTS, ALL_GATED_CAPABILITIES, installFakeBackend, status, type FakeRoute } from '../../../test/fakeBackend'
import { location } from '../../../test/fixtures'
import type { ClosureRead, WorktimeClosureHolidays, WorktimeClosurePerson } from '../../../api/types'
import { LocationDetailPage } from './LocationDetailPage'

// KAN-1882 — a location's page: the public holidays of this and next year, the garage's own free days
// and Betriebsferien, and the people's holidays entered from them.

const NORD = location({ id: 'loc-1', name: 'Zürich Nord', holidayCalendarId: 'cal-zh' })
const closure = (over: Partial<ClosureRead>): ClosureRead => ({
  id: 'cl-1', locationId: 'loc-1', kind: 'company_holidays', dayPart: 'whole', everyYear: false, startsOn: '2027-07-19',
  endsOn: '2027-07-25', reason: 'Sommerpause', version: 3, createdAt: '', updatedAt: '', createdBy: null, updatedBy: null, ...over,
})
const SUMMER = closure({})
const BERCHTOLD = closure({ id: 'cl-2', kind: 'extra_free_day', everyYear: true, startsOn: '2027-01-02', endsOn: '2027-01-02', reason: 'Berchtoldstag' })
const SECHSELAEUTEN = closure({ id: 'cl-3', kind: 'extra_free_day', dayPart: 'afternoon', startsOn: '2027-04-19', endsOn: '2027-04-19', reason: 'Sechseläuten' })

const HOLIDAYS: Record<string, [string, string][]> = {
  '2026': [['2026-04-03', 'Karfreitag']],
  '2027': [['2027-03-26', 'Karfreitag'], ['2027-03-29', 'Ostermontag'], ['2027-05-06', 'Auffahrt'], ['2027-05-17', 'Pfingstmontag']],
}
const person = (userId: string, userLabel: string, days: string | null, state: WorktimeClosurePerson['state'], absenceId: string | null = null): WorktimeClosurePerson => ({
  userId, userLabel, days, state, absenceId,
})
const MARCO = person('u-marco', 'Marco Rossi', '5', 'not_entered')
const SANDRA = person('u-sandra', 'Sandra Meier', '4', 'not_entered')
const holidaysOf = (people: WorktimeClosurePerson[]): WorktimeClosureHolidays => ({
  closureId: 'cl-1', name: 'Sommerpause', firstDay: '2027-07-19', lastDay: '2027-07-25', locationLabel: 'Zürich Nord', categoryId: 'cat-1',
  categories: [{ id: 'cat-1', name: 'Ferien', nameTranslations: {}, colour: 'green', needsApproval: true, takesHolidayDays: true, isSickness: false }],
  people,
})
const refusal = (code: number, reason: string) => status(code, { error: { code: 'refused', message: 'English for the log.', details: { reason } } })

const PEOPLE = /\/worktime\/closures\/cl-1\/holidays$/
const WITHDRAWAL = /\/worktime\/closures\/cl-1\/holidays\/withdrawal$/
const CLOSURE = /\/locations\/loc-1\/closures\/cl-1$/
const CLOSURES = /\/locations\/loc-1\/closures$/

const session = (accessRoles: string[], capabilities: readonly string[]): FakeRoute => ({
  method: 'GET', match: /\/auth\/me$/,
  handler: () => ({
    user: { id: 'user-1', dealershipId: 'dealership-1', firstName: 'Sara', lastName: 'Sales', email: 's@example.ch', phone: null, role: null, accessRoles, isDealerManager: false, employmentStatus: 'active', authIdentityId: 'a', status: 'active', version: 1, createdAt: '', updatedAt: '' },
    activeDealership: { id: 'dealership-1', legalName: 'Test Motors AG', status: 'active' }, memberships: [{ id: 'dealership-1', legalName: 'Test Motors AG' }],
    entitlements: ALL_ENTITLEMENTS, writableCapabilities: capabilities,
  }),
})
const STAFF = session(['platform_admin'], ALL_GATED_CAPABILITIES)
const READER = session(['sales'], ALL_GATED_CAPABILITIES.filter((c) => c !== 'locations'))

function open(extra: FakeRoute[] = [], items: ClosureRead[] = [SUMMER, BERCHTOLD, SECHSELAEUTEN], queryClient?: QueryClient) {
  const backend = installFakeBackend([
    ...extra,
    { method: 'GET', match: /\/dealerships\/dealership-1\/locations$/, handler: () => ({ items: [NORD] }) },
    { method: 'GET', match: /\/locations\/loc-1$/, handler: () => NORD },
    { method: 'GET', match: /\/locations\/loc-1\/opening-hours$/, handler: () => ({ locationId: 'loc-1', locationVersion: 1, perDepartment: false, hours: [] }) },
    { method: 'GET', match: CLOSURES, handler: () => ({ items }) },
    { method: 'GET', match: /\/holiday-calendars$/, handler: () => ({ items: [] }) },
    {
      method: 'GET', match: /\/holiday-calendars\/cal-zh\/dates$/,
      handler: (req) => {
        const year = new URL(req.url, 'http://x').searchParams.get('year') ?? ''
        return { calendarId: 'cal-zh', year: Number(year), items: HOLIDAYS[year].map(([date, label]) => ({ date, code: label, labelDe: label, labelFr: label, labelIt: label, labelEn: label, afternoonOnly: false })) }
      },
    },
    { method: 'GET', match: /\/bank-accounts$/, handler: () => refusal(404, 'x') },
  ])
  renderWithProviders(
    <Routes>
      <Route path="/administration/business/locations/:locationId" element={<LocationDetailPage />} />
    </Routes>,
    { route: '/administration/business/locations/loc-1', queryClient },
  )
  return backend
}

const user = userEvent.setup()
async function choose(entry: string, action: string) {
  await user.click(await screen.findByRole('button', { name: `Aktionen für ${entry}` }))
  await user.click(await screen.findByRole('menuitem', { name: action }))
  return within(await screen.findByRole('dialog'))
}
const field = (dialog: ReturnType<typeof within>, label: string) => dialog.getByLabelText((name: string) => name.startsWith(label), { selector: 'input[type="text"], input:not([type])' })

describe('a location\'s holidays and own closed days (KAN-1882)', () => {
  beforeEach(() => {
    vi.useFakeTimers({ toFake: ['Date'], now: new Date('2026-12-30T10:00:00Z') })
  })
  afterEach(() => {
    vi.useRealTimers()
  })

  it('lists the public holidays of this year and next, then the own days in two groups', async () => {
    open()
    const next = await screen.findByRole('table', { name: 'Feiertage 2027' })
    expect(within(next).getAllByRole('row').map((row) => row.textContent)).toEqual([
      '26.03.2027Karfreitag', '29.03.2027Ostermontag', '06.05.2027Auffahrt', '17.05.2027Pfingstmontag',
    ])
    expect(within(screen.getByRole('table', { name: 'Feiertage 2026' })).getByText('03.04.2026')).toBeInTheDocument()
    const own = await screen.findByRole('table', { name: 'Freie Tage des Betriebs' })
    expect(within(own).getByRole('row', { name: /Berchtoldstag/ })).toHaveTextContent('02.01.2027 (jedes Jahr)')
    expect(within(own).getByRole('row', { name: /Sechseläuten/ })).toHaveTextContent('19.04.2027 (Nachmittag)')
    const company = screen.getByRole('table', { name: 'Betriebsferien' })
    expect(within(company).getAllByRole('row')).toHaveLength(1)
    expect(company).toHaveTextContent('19.07.2027 – 25.07.2027')
    expect(next.compareDocumentPosition(own) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  })

  it('enters a yearly free day as one date, and asks nothing about the people', async () => {
    const backend = open([{ method: 'POST', match: CLOSURES, handler: () => BERCHTOLD }], [])
    await user.click(await screen.findByRole('button', { name: 'Freie Tage hinzufügen' }))
    const dialog = within(await screen.findByRole('dialog'))
    expect(dialog.queryByRole('switch')).toBeNull()
    await user.click(dialog.getByRole('radio', { name: 'Zusätzlicher freier Tag' }))
    await user.type(field(dialog, 'Bezeichnung'), 'Berchtoldstag')
    await user.click(dialog.getByRole('switch', { name: (n) => n.startsWith('Jedes Jahr') }))
    expect(dialog.queryByLabelText(/^Bis/)).toBeNull()
    await user.type(field(dialog, 'Datum'), '02.01.2027')
    await user.click(dialog.getByRole('button', { name: 'Speichern' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    expect(backend.callsTo(CLOSURES, 'POST')[0].body).toEqual({
      kind: 'extra_free_day', startsOn: '2027-01-02', endsOn: '2027-01-02', reason: 'Berchtoldstag', dayPart: 'whole', everyYear: true,
    })
    expect(backend.callsTo(/\/worktime\//)).toHaveLength(0)
  })

  it('drops the half day and «jedes Jahr» when the kind becomes Betriebsferien, and shows a refusal', async () => {
    const backend = open([{ method: 'PATCH', match: /\/closures\/cl-3$/, handler: () => refusal(422, 'closure_period_inverted') }])
    const dialog = await choose('Sechseläuten', 'Eintrag bearbeiten')
    expect(dialog.getByRole('textbox', { name: 'Dauer' })).toHaveValue('Nachmittag')
    await user.click(dialog.getByRole('radio', { name: 'Betriebsferien' }))
    expect(dialog.queryByRole('textbox', { name: 'Dauer' })).toBeNull()
    expect(dialog.queryByRole('switch')).toBeNull()
    await user.click(dialog.getByRole('button', { name: 'Speichern' }))
    expect(await dialog.findByRole('alert')).toHaveTextContent('Das Ende der Schliessung liegt vor ihrem Beginn.')
    const [call] = backend.callsTo(/\/closures\/cl-3$/, 'PATCH')
    expect(call.body).toMatchObject({ kind: 'company_holidays', dayPart: 'whole', everyYear: false })
    expect(call.headers.get('If-Match')).toBe('3')
  })

  it('after Betriebsferien were entered proposes five and four days and enters who is ticked', async () => {
    let people = [
      MARCO, SANDRA, person('u-beat', 'Beat Frei', null, 'no_pattern'), person('u-kurt', 'Kurt Weg', '5', 'already_away'),
      person('u-nora', 'Nora Null', '0', 'not_entered'),
    ]
    const backend = open(
      [
        { method: 'POST', match: CLOSURES, handler: () => SUMMER },
        { method: 'GET', match: PEOPLE, handler: () => holidaysOf(people) },
        {
          method: 'POST', match: PEOPLE,
          handler: () => {
            people = people.map((p) => (p.userId === 'u-marco' ? { ...p, state: 'entered', absenceId: 'abs-1' } : p))
            return holidaysOf(people)
          },
        },
      ],
      [SUMMER],
    )
    await user.click(await screen.findByRole('button', { name: 'Freie Tage hinzufügen' }))
    const form = within(await screen.findByRole('dialog'))
    await user.click(form.getByRole('radio', { name: 'Betriebsferien' }))
    await user.type(field(form, 'Bezeichnung'), 'Sommerpause')
    await user.type(field(form, 'Von'), '19.07.2027')
    await user.type(field(form, 'Bis'), '25.07.2027')
    await user.click(form.getByRole('button', { name: 'Speichern' }))

    const dialog = within(await screen.findByRole('dialog', { name: 'Ferien für alle Personen dieses Standorts eintragen' }))
    expect(await dialog.findByRole('row', { name: /Marco Rossi/ })).toHaveTextContent('Marco Rossi5Nicht eingetragen')
    expect(dialog.getByRole('row', { name: /Sandra Meier/ })).toHaveTextContent('Sandra Meier4Nicht eingetragen')
    expect(dialog.getByRole('row', { name: /Beat Frei/ })).toHaveTextContent('unbekanntKeine Arbeitszeit erfasst')
    expect(dialog.getByRole('checkbox', { name: 'Marco Rossi' })).toBeChecked()
    expect(dialog.getByRole('checkbox', { name: 'Beat Frei' })).not.toBeChecked()
    expect(dialog.getByRole('checkbox', { name: 'Nora Null' })).not.toBeChecked()
    expect(dialog.queryByRole('checkbox', { name: 'Kurt Weg' })).toBeNull()

    await user.click(dialog.getByRole('checkbox', { name: 'Sandra Meier' }))
    await user.click(dialog.getByRole('button', { name: 'Ferien eintragen' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    const [call] = backend.callsTo(PEOPLE, 'POST')
    expect(call.body).toEqual({ categoryId: 'cat-1', userIds: ['u-marco'] })
    expect(call.headers.get('Idempotency-Key')).toBeTruthy()
  })

  it('keeps the entry when the second step fails, and offers it again on the row', async () => {
    const backend = open([
      { method: 'GET', match: PEOPLE, handler: () => holidaysOf([MARCO, person('u-ina', 'Ina Ist', '5', 'entered', 'abs-7'), person('u-dora', 'Dora Dif', '5', 'differs', 'abs-8')]) },
      { method: 'POST', match: PEOPLE, handler: () => refusal(422, 'worktime_category_inactive') },
    ])
    const dialog = await choose('Sommerpause', 'Ferien der Personen eintragen')
    // Whose own days were set apart is not moved back unasked; the absence itself is one click away.
    expect(await dialog.findByRole('checkbox', { name: 'Dora Dif' })).not.toBeChecked()
    expect(dialog.getByRole('link', { name: 'Eingetragen. Absenz von Ina Ist öffnen' })).toHaveAttribute('href', '/time?absence=abs-7')
    await user.click(dialog.getByRole('button', { name: 'Ferien eintragen' }))
    expect(await dialog.findByRole('alert')).toHaveTextContent('Diese Absenzart gibt es nicht mehr.')
    expect(backend.callsTo(CLOSURES, 'POST')).toHaveLength(0)
    await user.click(dialog.getByRole('checkbox', { name: 'Marco Rossi' }))
    await user.click(dialog.getByRole('button', { name: 'Ferien eintragen' }))
    expect(await dialog.findByText('Wählen Sie mindestens eine Person.')).toBeInTheDocument()
    expect(backend.callsTo(PEOPLE, 'POST')).toHaveLength(1)
  })

  it('names who could not be entered', async () => {
    open([
      { method: 'GET', match: PEOPLE, handler: () => holidaysOf([MARCO, SANDRA]) },
      { method: 'POST', match: PEOPLE, handler: () => holidaysOf([{ ...MARCO, state: 'entered', absenceId: 'abs-1' }, { ...SANDRA, state: 'already_away' }]) },
    ])
    const dialog = await choose('Sommerpause', 'Ferien der Personen eintragen')
    await user.click(await dialog.findByRole('button', { name: 'Ferien eintragen' }))
    await waitFor(() => expect(dialog.queryByRole('alert')).toHaveTextContent('Nicht eingetragen: Sandra Meier.'))
  })

  it('proposes to move the holidays entered when the days were moved', async () => {
    open([
      { method: 'PATCH', match: CLOSURE, handler: () => closure({ endsOn: '2027-08-01', version: 4 }) },
      { method: 'GET', match: PEOPLE, handler: () => holidaysOf([person('u-marco', 'Marco Rossi', '10', 'differs', 'abs-1')]) },
    ])
    const form = await choose('Sommerpause', 'Eintrag bearbeiten')
    await user.clear(field(form, 'Bis'))
    await user.type(field(form, 'Bis'), '01.08.2027')
    await user.click(form.getByRole('button', { name: 'Speichern' }))
    const dialog = within(await screen.findByRole('dialog', { name: 'Ferien für alle Personen dieses Standorts eintragen' }))
    expect(await dialog.findByRole('checkbox', { name: 'Marco Rossi' })).toBeChecked()
  })

  const ENTERED = [
    { ...MARCO, state: 'entered' as const, absenceId: 'abs-1' }, { ...SANDRA, state: 'entered' as const, absenceId: 'abs-2' },
    person('u-kurt', 'Kurt Weg', '5', 'change_asked', 'abs-3'),
  ]

  it('asks at the removal whether the holidays go too, and takes them away first', async () => {
    const order: string[] = []
    const backend = open([
      { method: 'GET', match: PEOPLE, handler: () => holidaysOf(ENTERED) },
      { method: 'POST', match: WITHDRAWAL, handler: () => { order.push('holidays'); return { withdrawn: 2, left: [] } } },
      { method: 'DELETE', match: CLOSURE, handler: () => { order.push('closure'); return status(204, undefined) } },
    ])
    const dialog = await choose('Sommerpause', 'Eintrag entfernen')
    expect(await dialog.findByRole('checkbox', { name: 'Auch die Ferien von 2 Personen entfernen' })).toBeChecked()
    expect(dialog.getByText(/^Die Ferien von Kurt Weg bleiben bestehen/)).toBeInTheDocument()
    expect(order).toEqual([])
    await user.click(dialog.getByRole('button', { name: 'Entfernen' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    expect(order).toEqual(['holidays', 'closure'])
    // The list of a closure that is gone is not asked for again.
    expect(backend.callsTo(PEOPLE, 'GET')).toHaveLength(1)
    expect(backend.callsTo(CLOSURE, 'DELETE')[0].headers.get('If-Match')).toBe('3')
  })

  it('leaves the holidays when they are to stay, and shows a refused removal', async () => {
    const backend = open([
      { method: 'GET', match: PEOPLE, handler: () => holidaysOf(ENTERED) },
      { method: 'DELETE', match: CLOSURE, handler: () => status(409, { error: { code: 'conflict', message: 'Stale.', details: { currentVersion: 4 } } }) },
    ])
    const dialog = await choose('Sommerpause', 'Eintrag entfernen')
    await user.click(await dialog.findByRole('checkbox', { name: 'Auch die Ferien von 2 Personen entfernen' }))
    await user.click(dialog.getByRole('button', { name: 'Entfernen' }))
    expect(await dialog.findByRole('alert')).toBeInTheDocument()
    expect(backend.callsTo(WITHDRAWAL)).toHaveLength(0)
  })

  it('says that the holidays are gone when the removal fails after they were withdrawn (KAN-1918)', async () => {
    const backend = open([
      { method: 'GET', match: PEOPLE, handler: () => holidaysOf(ENTERED) },
      { method: 'POST', match: WITHDRAWAL, handler: () => ({ withdrawn: 2, left: [] }) },
      { method: 'DELETE', match: CLOSURE, handler: () => status(409, { error: { code: 'conflict', message: 'Stale.', details: { currentVersion: 4 } } }) },
    ])
    const dialog = await choose('Sommerpause', 'Eintrag entfernen')
    expect(await dialog.findByRole('checkbox', { name: 'Auch die Ferien von 2 Personen entfernen' })).toBeChecked()
    await user.click(dialog.getByRole('button', { name: 'Entfernen' }))
    expect(await dialog.findByText('Die Ferien der Personen wurden bereits entfernt. Sie können sie in der Zeile wieder eintragen.')).toBeInTheDocument()
    expect(dialog.getByRole('alert')).toBeInTheDocument()
    // Withdrawn once: a second try removes only the closure; whose holidays stayed is still said.
    expect(dialog.queryByRole('checkbox')).toBeNull()
    expect(dialog.getByText(/^Die Ferien von Kurt Weg bleiben bestehen/)).toBeInTheDocument()
    await user.click(dialog.getByRole('button', { name: 'Entfernen' }))
    await waitFor(() => expect(backend.callsTo(CLOSURE, 'DELETE')).toHaveLength(2))
    expect(backend.callsTo(WITHDRAWAL, 'POST')).toHaveLength(1)
  })

  it('asks at the removal of a free day about the holidays still entered from it (KAN-1918)', async () => {
    const FORMER = closure({ id: 'cl-1', kind: 'extra_free_day', reason: 'Sommerpause' })
    const order: string[] = []
    open([
      { method: 'GET', match: PEOPLE, handler: () => holidaysOf([{ ...MARCO, days: '0', state: 'entered', absenceId: 'abs-1' }]) },
      { method: 'POST', match: WITHDRAWAL, handler: () => { order.push('holidays'); return { withdrawn: 1, left: [] } } },
      { method: 'DELETE', match: CLOSURE, handler: () => { order.push('closure'); return status(204, undefined) } },
    ], [FORMER])
    const dialog = await choose('Sommerpause', 'Eintrag entfernen')
    expect(await dialog.findByRole('checkbox', { name: 'Auch die Ferien von 1 Person entfernen' })).toBeChecked()
    await user.click(dialog.getByRole('button', { name: 'Entfernen' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    expect(order).toEqual(['holidays', 'closure'])
  })

  it('removes a free day from which nobody has holidays without asking, and asks the server once (KAN-1918)', async () => {
    // The app's own retry rule, not the harness's «never»: a 404 here is an answer, not a failure to retry.
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: retryUnlessRefused, gcTime: 0 }, mutations: { retry: false } } })
    const FREE_PEOPLE = /\/worktime\/closures\/cl-2\/holidays$/
    const backend = open([
      { method: 'GET', match: FREE_PEOPLE, handler: () => refusal(404, 'worktime_closure_not_found') },
      { method: 'DELETE', match: /\/locations\/loc-1\/closures\/cl-2$/, handler: () => status(204, undefined) },
    ], undefined, queryClient)
    const dialog = await choose('Berchtoldstag', 'Eintrag entfernen')
    await waitFor(() => expect(backend.callsTo(FREE_PEOPLE, 'GET')).toHaveLength(1))
    await user.click(dialog.getByRole('button', { name: 'Entfernen' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull(), { timeout: 900 })
    expect(backend.callsTo(FREE_PEOPLE, 'GET')).toHaveLength(1)
    expect(backend.callsTo(/\/locations\/loc-1\/closures\/cl-2$/, 'DELETE')).toHaveLength(1)
  })

  it('removes nothing while it is not known whose holidays are entered', async () => {
    const backend = open([{ method: 'GET', match: PEOPLE, handler: () => refusal(422, 'x') }])
    const dialog = await choose('Sommerpause', 'Eintrag entfernen')
    expect(await dialog.findByRole('alert', undefined, { timeout: 5000 })).toHaveTextContent(/./)
    await user.click(dialog.getByRole('button', { name: 'Entfernen' }))
    expect(backend.callsTo(CLOSURE, 'DELETE')).toHaveLength(0)
    expect(dialog.getByRole('button', { name: 'Erneut versuchen' })).toBeInTheDocument()
  })

  it('asks for the holidays entered when Betriebsferien become a free day', async () => {
    const backend = open([
      { method: 'GET', match: PEOPLE, handler: () => holidaysOf(ENTERED) },
      { method: 'PATCH', match: CLOSURE, handler: () => closure({ kind: 'extra_free_day', version: 4 }) },
      { method: 'POST', match: WITHDRAWAL, handler: () => ({ withdrawn: 2, left: [] }) },
    ])
    const form = await choose('Sommerpause', 'Eintrag bearbeiten')
    await user.click(form.getByRole('radio', { name: 'Zusätzlicher freier Tag' }))
    await user.click(form.getByRole('button', { name: 'Speichern' }))
    const dialog = within(await screen.findByRole('dialog', { name: 'Eingetragene Ferien entfernen?' }))
    expect(dialog.getByText(/noch Ferien von 2 Personen eingetragen/)).toBeInTheDocument()
    expect(backend.callsTo(WITHDRAWAL)).toHaveLength(0)
    await user.click(dialog.getByRole('button', { name: 'Ferien entfernen' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    expect(backend.callsTo(WITHDRAWAL, 'POST')).toHaveLength(1)
  })

  it('shows Nexotec staff the entries but nothing of the people', async () => {
    const backend = open([STAFF, { method: 'DELETE', match: CLOSURE, handler: () => status(204, undefined) }])
    await user.click(await screen.findByRole('button', { name: 'Aktionen für Sommerpause' }))
    expect((await screen.findAllByRole('menuitem')).map((item) => item.textContent)).toEqual(['Eintrag bearbeiten', 'Eintrag entfernen'])
    await user.click(screen.getByRole('menuitem', { name: 'Eintrag entfernen' }))
    const dialog = within(await screen.findByRole('dialog'))
    expect(dialog.getByText('Bereits eingetragene Ferien der Personen bleiben bestehen.')).toBeInTheDocument()
    await user.click(dialog.getByRole('button', { name: 'Entfernen' }))
    await waitFor(() => expect(backend.callsTo(CLOSURE, 'DELETE')).toHaveLength(1))
    expect(backend.callsTo(/\/worktime\//)).toHaveLength(0)
  })

  it('reads only, for a role without the write', async () => {
    const backend = open([READER])
    expect(await screen.findByText('Berchtoldstag')).toBeInTheDocument()
    expect(screen.getByText('Sommerpause')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Freie Tage hinzufügen' })).toBeNull()
    expect(screen.queryByRole('button', { name: /^Aktionen für/ })).toBeNull()
    expect(backend.callsTo(/\/worktime\//)).toHaveLength(0)
  })
})
