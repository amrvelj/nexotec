// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Route, Routes, useLocation } from 'react-router-dom'
import i18n from '../../../i18n'
import { PhoneLayout } from '../../../layout/PhoneLayout'
import { PHONE_QUERY, PhoneStart } from '../../../shared/PhoneStart'
import { enterTime } from '../../../test/enterDate'
import { ALL_ENTITLEMENTS, ALL_GATED_CAPABILITIES, installFakeBackend, status, type FakeRoute } from '../../../test/fakeBackend'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { PhoneTimePage } from './PhoneTimePage'
import { aDay, NO_MAY, personDays, presence } from '../test/dayFixtures'
import { TimePage } from './TimePage'

// KAN-1873 — «Meine Zeit» on the phone (Z.13): the list, «Absenz beantragen», «Krank melden».

const t = (key: string, options?: Record<string, unknown>) => i18n.t(key, options)
const at = (path: string) => new RegExp(`^/dealerships/dealership-1/worktime/${path}$`)

const kind = (id: string, name: string, extra: Record<string, unknown> = {}) => ({
  id, name, nameTranslations: {}, colour: 'red', needsApproval: false, takesHolidayDays: false, isSickness: false, ...extra,
})
// Renamed by the Betrieb: found by what the server says, never by its name.
const KINDS = [kind('c-1', 'Ferien', { needsApproval: true, takesHolidayDays: true }), kind('c-2', 'Krank gemeldet', { isSickness: true }), kind('c-3', 'Unfall')]
const MAY = { change: false, withdraw: false, askChange: false, askCancellation: false, withdrawChange: false, decide: false, decideChange: false }
const absence = (extra: Record<string, unknown> = {}) => ({
  id: 'a-1', userId: 'marco', userLabel: 'Marco Bianchi', category: { ...KINDS[0], isActive: true }, state: 'requested',
  firstDay: '2027-02-15', lastDay: '2027-02-19', weekdays: null, excludedDays: [], part: 'whole', startsAt: null, endsAt: null,
  days: '5.0', hint: null, note: null, enteredByName: 'Marco Bianchi', enteredAt: '2027-01-05T08:00:00Z', decidedByName: null,
  decidedAt: null, refusalReason: null, openChange: null, history: [], may: { ...MAY, withdraw: true }, version: 3, ...extra,
})
/** Monday to Friday; 1 February 2027 is a Monday. */
const PATTERN = {
  id: 'p-1', validFrom: '2027-01-04', validTo: null, stamps: true, twoWeeks: false, weekOneStartsOn: '2027-01-04', templateName: null,
  templateAdapted: false, weekMinutes: 2550, percent: 100, breaksTakenOff: [], mayChange: false,
  days: [1, 2, 3, 4, 5].map((weekday) => ({
    week: 1, weekday, startsAt: '07:30:00', endsAt: '12:00:00', secondStartsAt: '13:00:00', secondEndsAt: '17:00:00', targetMinutes: 510,
  })),
}

function install({ mine = [], kinds = KINDS, current = PATTERN, workshop = false, writable = ALL_GATED_CAPABILITIES, staff = false, extra = [] }: {
  mine?: unknown[]
  kinds?: unknown[]
  current?: unknown
  workshop?: boolean
  writable?: string[]
  staff?: boolean
  extra?: FakeRoute[]
} = {}) {
  return installFakeBackend([
    ...extra,
    {
      method: 'GET',
      match: /\/auth\/me$/,
      handler: () => ({
        user: { id: 'marco', firstName: 'Marco', lastName: 'Bianchi', email: 'marco@example.ch', accessRoles: staff ? ['platform_admin'] : ['sales'], status: 'active' },
        activeDealership: { id: 'dealership-1', legalName: 'Garage Muster AG', status: 'active' },
        memberships: [{ id: 'dealership-1', legalName: 'Garage Muster AG' }],
        // Not Aftersales': the page is behind no module.
        entitlements: workshop ? ALL_ENTITLEMENTS : [],
        writableCapabilities: writable,
      }),
    },
    { method: 'GET', match: /\/me\/preferences\/ui$/, handler: () => ({ payload: { schemaVersion: 1, uiLanguage: 'de' } }) },
    { method: 'GET', match: at('absence-choices'), handler: () => ({ items: kinds }) },
    { method: 'GET', match: at('people/marco/absences'), handler: () => ({ items: mine }) },
    { method: 'GET', match: /\/worktime\/people\/marco\/days/, handler: () => personDays([]) },
    { method: 'GET', match: at('people/marco/patterns'), handler: () => ({ userId: 'marco', userLabel: 'Marco Bianchi', version: 1, fullWeekMinutes: 2550, current, upcoming: [], earlier: [] }) },
    { method: 'POST', match: at('people/marco/absences'), handler: ({ body }) => absence({ ...(body as object), state: 'approved' }) },
  ])
}

const Address = () => {
  const { pathname, search } = useLocation()
  return <output data-testid="address">{pathname + search}</output>
}
const open = (route = '/my-time') =>
  renderWithProviders(
    <>
      <Routes>
        <Route element={<PhoneLayout />}>
          <Route path="/my-time" element={<PhoneTimePage />} />
        </Route>
        <Route path="/time" element={<TimePage />} />
        <Route path="/" element={<PhoneStart><p>Dashboard</p></PhoneStart>} />
        <Route path="*" element={null} />
      </Routes>
      <Address />
    </>,
    { route },
  )
const press = async (key: string) => userEvent.click(await screen.findByRole('button', { name: t(key) }))
const report = async () => {
  await press('worktime.sick.report')
  return screen.findByRole('dialog', { name: t('worktime.sick.report') })
}
const send = (dialog: HTMLElement) => userEvent.click(within(dialog).getByRole('button', { name: t('worktime.sick.report') }))
const sent = (backend: ReturnType<typeof install>) => backend.callsTo(at('people/marco/absences'), 'POST')
const fromNowOn = (dialog: HTMLElement) => userEvent.click(within(dialog).getByRole('radio', { name: t('worktime.sick.length.rest') }))
const time = (dialog: HTMLElement, field: 'startsAt' | 'endsAt') =>
  within(dialog).getByLabelText<HTMLInputElement>((name) => name.startsWith(t(`worktime.dialog.${field}`)))

function inWindow(phone: boolean) {
  vi.stubGlobal('matchMedia', (query: string) => ({
    matches: query === PHONE_QUERY && phone, media: query, addEventListener: () => {}, removeEventListener: () => {}, addListener: () => {}, removeListener: () => {},
  }))
}

beforeEach(() => {
  // Monday, 08:40 in Zurich.
  vi.useFakeTimers({ toFake: ['Date'], now: new Date('2027-02-01T07:40:00Z') })
})
afterEach(async () => {
  cleanup()
  vi.useRealTimers()
  vi.unstubAllGlobals()
  window.sessionStorage.clear()
  await i18n.changeLanguage('de')
})

describe('«Meine Zeit» on the phone', () => {
  it('lists the absences with days and state, and a row opens the absence', async () => {
    install({ mine: [absence(), absence({ id: 'a-2', firstDay: '2027-07-16', lastDay: '2027-07-16', days: '1.0', state: 'approved', decidedByName: 'Urs Brunner', decidedAt: '2027-01-07T08:00:00Z' })], extra: [{ method: 'GET', match: at('absences/a-1'), handler: () => absence() }] })
    open()
    expect(await screen.findByRole('heading', { level: 1, name: 'Meine Zeit' })).toBeInTheDocument()
    const rows = await within(await screen.findByRole('region', { name: 'Meine Absenzen' })).findAllByRole('link')
    expect(rows[0]).toHaveTextContent('FerienBeantragtMo 15.02. bis Fr 19.02.2027 · 5 Tage')
    expect(rows[1]).toHaveTextContent('BewilligtFr 16.07.2027 · 1 Tag')
    await userEvent.click(rows[0])
    const dialog = await screen.findByRole('dialog', { name: t('worktime.detail.title') })
    expect(await within(dialog).findByRole('button', { name: t('worktime.act.withdraw') })).toBeInTheDocument()
  })

  it('says when there is nothing yet, and when the list could not be read', async () => {
    install()
    open()
    expect(await screen.findByText(t('worktime.mine.empty'))).toBeInTheDocument()
    cleanup()
    install({ extra: [{ method: 'GET', match: at('people/marco/absences'), handler: () => status(500, {}) }] })
    open()
    expect(await screen.findByRole('alert')).toBeInTheDocument()
  })

  it('asks for an absence in the form the desk has', async () => {
    install()
    open()
    await press('worktime.request')
    expect(await screen.findByRole('dialog', { name: 'Absenz beantragen' })).toBeInTheDocument()
  })

  it('offers neither button to who may only read', async () => {
    install({ writable: [] })
    open()
    await screen.findByText(t('worktime.mine.empty'))
    expect(screen.queryByRole('button', { name: t('worktime.request') })).toBeNull()
    expect(screen.queryByRole('button', { name: t('worktime.sick.report') })).toBeNull()
  })

  it('tells a Nexotec account that it has no time here, and reads nothing', async () => {
    const backend = install({ staff: true })
    open()
    expect(await screen.findByTestId('time-refusal')).toHaveTextContent(t('worktime.notForStaff'))
    expect(backend.callsTo(/\/worktime\//, 'GET')).toHaveLength(0)
  })

  for (const [who, home, session] of [
    ['who works in the workshop', '/workshop', { workshop: true }],
    ['who only reads it', '/', { writable: [] }],
  ] as const) {
    it(`goes back to ${home} for ${who}`, async () => {
      install({ ...session, writable: 'writable' in session ? [] : undefined })
      open()
      await press('worktime.phone.back')
      expect(screen.getByTestId('address').textContent).toBe(home)
    })
  }

  it('is the first screen of everybody else: no way back, but «Alle Bereiche» in the menu, kept in this tab', async () => {
    inWindow(true)
    install()
    open('/')
    await screen.findByRole('heading', { level: 1, name: 'Meine Zeit' })
    expect(screen.queryByRole('button', { name: t('worktime.phone.back') })).toBeNull()
    await press('shell.phoneMenu.open')
    await userEvent.click(await screen.findByRole('menuitem', { name: 'Alle Bereiche' }))
    expect(await screen.findByText('Dashboard')).toBeInTheDocument()
    expect(screen.getByTestId('address').textContent).toBe('/')
    // Opened again from there, «Meine Zeit» leads back to it.
    cleanup()
    install()
    open()
    await press('worktime.phone.back')
    expect(await screen.findByText('Dashboard')).toBeInTheDocument()
  })

  it('has the language and signing out in its menu', async () => {
    install()
    open()
    await press('shell.phoneMenu.open')
    const menu = await screen.findByRole('menu')
    expect(within(menu).getAllByRole('menuitemradio')).toHaveLength(4)
    expect(within(menu).getAllByRole('menuitem').map((item) => item.textContent)).toEqual(['Alle Bereiche', 'Abmelden'])
  })
})

describe('the stamp and today on the phone (KAN-1876; Z.13)', () => {
  const stamp = (state: Record<string, unknown>): FakeRoute => ({
    method: 'GET', match: at('my-stamp'), handler: () => ({ stamps: true, open: null, missing: [], noticeDue: false, hoursToday: [], ...state }),
  })
  const days = (day: ReturnType<typeof aDay>): FakeRoute => ({
    method: 'GET', match: /\/worktime\/people\/marco\/days/, handler: ({ params }) => personDays([{ ...day, day: params.get('from')! }]),
  })
  const today = () => screen.findByRole('region', { name: 'Heute' })

  it('stands on top with since when, above the hours of today, the times and the sum up to now', async () => {
    const came = presence('2027-02-01', '07:28', null, { may: { ...NO_MAY, correct: true } })
    install({ extra: [stamp({ open: { id: came.id, startedAt: came.startedAt } }), days(aDay('2027-02-01', { actualMinutes: 72, presences: [came] }))] })
    open()
    const go = await screen.findByRole('button', { name: 'Gehen · da seit 07:28' })
    expect(go).toHaveTextContent('Gehenda seit 07:28')
    const card = await today()
    await within(card).findByText('Arbeitszeit 07:30 bis 12:00, 13:00 bis 17:00')
    expect(card).toHaveTextContent('ab 07:28')
    expect(card).toHaveTextContent('Heute bis jetzt, 08:401:12')
    expect(within(card).getByRole('button', { name: /^Korrigieren/ })).toBeInTheDocument()
    const absences = await screen.findByRole('region', { name: 'Meine Absenzen' })
    expect(go.compareDocumentPosition(card)).toBe(Node.DOCUMENT_POSITION_FOLLOWING)
    expect(card.compareDocumentPosition(absences)).toBe(Node.DOCUMENT_POSITION_FOLLOWING)
  })

  it('names a free day and promises no hours on it', async () => {
    install({ extra: [stamp({}), days(aDay('2027-02-01', { targetMinutes: 0, actualMinutes: 0, nonWorking: [{ kind: 'public_holiday', part: 'whole', name: 'Lichtmess', nameTranslations: {} }] }))] })
    open()
    const card = await today()
    expect(await within(card).findByText('Heute ist keine Arbeitszeit vorgesehen.')).toBeInTheDocument()
    expect(card).toHaveTextContent('Lichtmess')
    expect(card).not.toHaveTextContent('07:30')
  })

  it('shows a «Gehen» put off, and opens its day', async () => {
    const left = presence('2027-01-29', '13:02', null, { endMissing: true, may: { ...NO_MAY, complete: true } })
    install({ extra: [stamp({ missing: [{ id: left.id, day: '2027-01-29', startedAt: left.startedAt, version: 1 }] }), days(aDay('2027-01-29', { presences: [left] }))] })
    open()
    await userEvent.click(await screen.findByRole('button', { name: 'Gehen fehlt: Fr 29.01.2027' }))
    const card = await screen.findByRole('region', { name: 'Fr 29.01.2027' })
    expect(await within(card).findByRole('button', { name: /^Gehen nachtragen/ })).toBeInTheDocument()
    expect(screen.getByTestId('address').textContent).toBe('/my-time?day=2027-01-29')
  })

  it('has neither for who does not stamp, and reads no day for them', async () => {
    const backend = install()
    open()
    await screen.findByText(t('worktime.mine.empty'))
    expect(document.querySelector('[data-stamp]')).toBeNull()
    expect(screen.queryByRole('region', { name: 'Heute' })).toBeNull()
    expect(backend.callsTo(/\/days/, 'GET')).toHaveLength(0)
  })
})

describe('«Krank melden»', () => {
  it('reports the whole of today, with the kind the server names and no note', async () => {
    const backend = install()
    open()
    const dialog = await report()
    expect(dialog).toHaveTextContent('Mo 01.02.2027')
    expect(await within(dialog).findByText(/braucht keine Bewilligung/)).toBeInTheDocument()
    // Nothing about the illness is asked for.
    expect(within(dialog).queryAllByRole('textbox')).toHaveLength(0)
    await send(dialog)
    await waitFor(() => expect(sent(backend)).toHaveLength(1))
    expect(sent(backend)[0].body).toEqual({
      categoryId: 'c-2', firstDay: '2027-02-01', lastDay: '2027-02-01', weekdays: null, excludedDays: [], part: 'whole', startsAt: null, endsAt: null, note: null,
    })
    expect(sent(backend)[0].headers.get('Idempotency-Key')).toBeTruthy()
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    // The list is read again, with the new one in it.
    await waitFor(() => expect(backend.callsTo(at('people/marco/absences'), 'GET').length).toBeGreaterThan(1))
  })

  it('reports the rest of the day, from now to the end of the work of today', async () => {
    const backend = install()
    open()
    const dialog = await report()
    await fromNowOn(dialog)
    await waitFor(() => expect(time(dialog, 'endsAt').value).toBe('17:00'))
    expect(time(dialog, 'startsAt').value).toBe('08:40')
    enterTime(time(dialog, 'startsAt'), '09:15')
    await send(dialog)
    await waitFor(() => expect(sent(backend)).toHaveLength(1))
    expect(sent(backend)[0].body).toMatchObject({ part: 'hours', startsAt: '09:15', endsAt: '17:00', firstDay: '2027-02-01' })
  })

  it('asks for the end when the hours of work are not known', async () => {
    const backend = install({ current: null })
    open()
    const dialog = await report()
    await fromNowOn(dialog)
    await send(dialog)
    expect(await within(dialog).findByText(t('worktime.missing.endsAt'))).toBeInTheDocument()
    expect(sent(backend)).toHaveLength(0)
    enterTime(time(dialog, 'endsAt'), '16:30')
    await send(dialog)
    await waitFor(() => expect(sent(backend)[0]?.body).toMatchObject({ startsAt: '08:40', endsAt: '16:30' }))
  })

  it('lets the person choose where the Betrieb has no such kind any more', async () => {
    const backend = install({ kinds: [KINDS[0], KINDS[2]] })
    open()
    const dialog = await report()
    const field = await within(dialog).findByRole('textbox', { name: /^Art/ })
    await send(dialog)
    expect(await within(dialog).findByText(t('worktime.missing.category'))).toBeInTheDocument()
    expect(sent(backend)).toHaveLength(0)
    await userEvent.click(field)
    await userEvent.click(await screen.findByRole('option', { name: 'Unfall' }))
    await send(dialog)
    await waitFor(() => expect(sent(backend)[0]?.body).toMatchObject({ categoryId: 'c-3' }))
  })

  it('says so when the Betrieb wants to approve it', async () => {
    install({ kinds: [kind('c-2', 'Krankheit', { isSickness: true, needsApproval: true })] })
    open()
    expect(await within(await report()).findByText(/^Braucht eine Bewilligung/)).toBeInTheDocument()
  })

  it('stays open with the reason when it is refused', async () => {
    install({ extra: [{ method: 'POST', match: at('people/marco/absences'), handler: () => status(409, { error: { code: 'conflict', message: 'x', details: { reason: 'worktime_absence_overlaps' } } }) }] })
    open()
    const dialog = await report()
    await within(dialog).findByText(/braucht keine Bewilligung/)
    await send(dialog)
    expect(await within(dialog).findByRole('alert')).toHaveTextContent(/\S/)
  })
})

describe('/time in a phone\'s window', () => {
  it('opens the phone\'s page and keeps the absence a notification names', async () => {
    inWindow(true)
    install({ extra: [{ method: 'GET', match: at('absences/a-1'), handler: () => absence() }] })
    open('/time?absence=a-1')
    expect(await screen.findByRole('dialog', { name: t('worktime.detail.title') })).toBeInTheDocument()
    expect(screen.getByTestId('address').textContent).toBe('/my-time?absence=a-1')
  })

  it('stays the desk\'s page in a wider one', async () => {
    inWindow(false)
    install()
    open('/time')
    expect(await screen.findByRole('tab', { name: 'Meine Zeit' })).toBeInTheDocument()
    expect(screen.getByTestId('address').textContent).toBe('/time')
  })
})
