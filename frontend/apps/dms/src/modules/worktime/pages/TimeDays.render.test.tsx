// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useLocation } from 'react-router-dom'
import type { WorktimeDayRead } from '../../../api/types'
import i18n from '../../../i18n'
import { enterTime } from '../../../test/enterDate'
import { ALL_ENTITLEMENTS, ALL_GATED_CAPABILITIES, installFakeBackend, status, type FakeRoute } from '../../../test/fakeBackend'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { aDay, correction, dayOff, NO_MAY, personDays, presence } from '../test/dayFixtures'
import { PhoneTimePage } from './PhoneTimePage'
import { TimePage } from './TimePage'

// KAN-1876 — «Meine Zeit»: today, the week, the month and the times written by hand (Z.04).

const t = (key: string, options?: Record<string, unknown>) => i18n.t(key, options)
const DAYS = /\/worktime\/people\/marco\/days/
const PRESENCES = /\/worktime\/people\/marco\/presences$/
const CORRECTIONS = /\/worktime\/presences\/[^/]+\/corrections$/
const OWN_TODAY = { ...NO_MAY, correct: true }

const TODAY = '2027-01-11'
const today = (extra: Partial<WorktimeDayRead> = {}) =>
  aDay(TODAY, {
    actualMinutes: 206,
    differenceMinutes: -284,
    presences: [presence(TODAY, '07:28', null, { may: OWN_TODAY })],
    may: { add: true, addNeedsReason: false },
    ...extra,
  })

/** The week of the drawing, 04. to 08.01.2027. */
const WEEK = [
  aDay('2027-01-04', { actualMinutes: 501, differenceMinutes: 11, presences: [presence('2027-01-04', '07:26', '12:01'), presence('2027-01-04', '12:58', '17:04')] }),
  aDay('2027-01-05', { presences: [presence('2027-01-05', '07:28', '09:00'), presence('2027-01-05', '09:20', '12:00'), presence('2027-01-05', '13:00', '17:00')] }),
  aDay('2027-01-06', {
    absences: [{ label: { id: 'c-1', name: 'Vacances', nameTranslations: { de: 'Ferien' }, colour: 'green' }, part: 'morning', startsAt: null, endsAt: null } as WorktimeDayRead['absences'][number]],
    nonWorking: [{ kind: 'public_holiday', part: 'afternoon', name: 'Epiphanie', nameTranslations: { de: 'Dreikönigstag' } }],
  }),
  aDay('2027-01-07', {
    actualMinutes: 487,
    differenceMinutes: -3,
    presences: [
      presence('2027-01-07', '07:10', '12:00', {
        corrections: [
          correction({
            oldStartedAt: '2027-01-07T06:31:00Z', oldEndedAt: '2027-01-07T11:00:00Z', newStartedAt: '2027-01-07T06:10:00Z', newEndedAt: '2027-01-07T11:00:00Z',
            byName: 'Urs Brunner', byThePerson: false, reason: 'Panne auf der A1', at: '2027-01-08T08:00:00Z',
          }),
        ],
      }),
    ],
  }),
  aDay('2027-01-08', {
    actualMinutes: 0,
    differenceMinutes: -490,
    presences: [presence('2027-01-08', '12:59', null, { id: 'open', endMissing: true, version: 1, may: { ...NO_MAY, complete: true } })],
  }),
  dayOff('2027-01-09'),
  dayOff('2027-01-10'),
]
const TOTAL = { targetMinutes: 2450, actualMinutes: 2532, differenceMinutes: 82, throughDay: '2027-01-10' }
const THIS_WEEK = [today(), ...['12', '13', '14', '15'].map((day) => aDay(`2027-01-${day}`, { actualMinutes: null, differenceMinutes: null })), dayOff('2027-01-16', { actualMinutes: null }), dayOff('2027-01-17', { actualMinutes: null })]

function install({ day = today(), days = {}, extra = [] }: { day?: WorktimeDayRead; days?: Record<string, unknown>; extra?: FakeRoute[] } = {}) {
  const answers: Record<string, unknown> = { [`${TODAY}..${TODAY}`]: personDays([day]), '2027-01-11..2027-01-17': personDays([day, ...THIS_WEEK.slice(1)]), '2027-01-04..2027-01-10': personDays(WEEK, TOTAL), ...days }
  return installFakeBackend([
    ...extra,
    {
      method: 'GET',
      match: /\/auth\/me$/,
      handler: () => ({
        user: { id: 'marco', firstName: 'Marco', lastName: 'Bianchi', email: 'marco@example.ch', accessRoles: ['aftersales'], status: 'active' },
        activeDealership: { id: 'dealership-1', legalName: 'Garage Muster AG', status: 'active' },
        memberships: [{ id: 'dealership-1', legalName: 'Garage Muster AG' }],
        entitlements: ALL_ENTITLEMENTS,
        writableCapabilities: ALL_GATED_CAPABILITIES,
      }),
    },
    { method: 'GET', match: /\/worktime\/people-i-lead$/, handler: () => ({ items: [], all: false }) },
    { method: 'GET', match: /\/worktime\/people\/marco\/absences$/, handler: () => ({ items: [] }) },
    {
      method: 'GET',
      match: DAYS,
      handler: ({ params }) => {
        const range = `${params.get('from')}..${params.get('to')}`
        if (!(range in answers)) throw new Error(`no days for ${range}`)
        return answers[range]
      },
    },
  ])
}

/** How each period was asked for: 'poll' is a background request, which the session guard does not count as activity. */
const readsOf = (backend: ReturnType<typeof install>) =>
  Object.fromEntries(
    backend.callsTo(DAYS, 'GET').map(({ params, headers }) => [`${params.get('from')}..${params.get('to')}`, headers.get('X-DMS-Background')]),
  )

const Address = () => <output data-testid="address">{useLocation().search}</output>
const open = (search = '', page = <TimePage />) =>
  renderWithProviders(
    <>
      {page}
      <Address />
    </>,
    { route: `/time${search}` },
  )
const table = (name: RegExp | string) => screen.findByRole('table', { name })
const rows = (inside: HTMLElement) => within(inside).getAllByRole('row').slice(1).map((row) => within(row).queryAllByRole('cell').map((cell) => cell.textContent))
const action = (key: string, day: string) => screen.findByRole('button', { name: `${t(key)}: ${day}` })
const dialogNamed = (name: string) => screen.findByRole('dialog', { name })
const field = (dialog: HTMLElement, key: string) => within(dialog).getByRole('textbox', { name: new RegExp(`^${t(key)}`) })
const save = (dialog: HTMLElement, key = 'common.save') => userEvent.click(within(dialog).getByRole('button', { name: t(key) }))

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['Date'], now: new Date('2027-01-11T10:14:00Z') })
})
afterEach(async () => {
  vi.useRealTimers()
  await i18n.changeLanguage('de')
})

describe('today', () => {
  it('says since when, up to when it was read, and the sum of the server', async () => {
    const backend = install()
    open()
    const bar = await screen.findByRole('region', { name: 'Heute' })
    expect(bar).toHaveTextContent('Heute, Mo 11.01.2027')
    expect(bar).toHaveTextContent('Da seit 07:28')
    expect(bar).toHaveTextContent(/bis jetzt, 11:14.*3:26/)
    // From 07:00 to 17:30: present from 07:28 to 11:14, the marker at its end.
    const drawn = (name: string) => [...bar.querySelectorAll<HTMLElement>(`[data-today="${name}"]`)].map((block) => parseFloat(block.style.left))
    expect(drawn('hours')).toHaveLength(2)
    expect(drawn('present')[0]).toBeLessThan(drawn('hours')[0])
    expect(drawn('now')[0]).toBeGreaterThan(drawn('present')[0])
    await table(/^Woche 2/)
    expect(readsOf(backend)).toEqual({ [`${TODAY}..${TODAY}`]: 'poll', '2027-01-11..2027-01-17': null })
  })

  it('says when the person left, and that nothing is stamped yet', async () => {
    install({ day: today({ presences: [presence(TODAY, '07:28', '10:30')] }) })
    const view = open()
    expect(await screen.findByRole('region', { name: 'Heute' })).toHaveTextContent('Gegangen um 10:30')
    view.unmount()
    install({ day: today({ presences: [], actualMinutes: 0 }) })
    open()
    expect(await screen.findByRole('region', { name: 'Heute' })).toHaveTextContent('Noch nicht gestempelt')
  })

  it('is not drawn for who does not stamp', async () => {
    install({ day: today({ stamps: false, presences: [], may: { add: false, addNeedsReason: false } }) })
    open()
    await table(/^Woche 2/)
    expect(screen.queryByRole('region', { name: 'Heute' })).not.toBeInTheDocument()
  })
})

describe('the week', () => {
  it('shows come, go, target, actual and difference of each day, and the sum the server made', async () => {
    install()
    open('?from=2027-01-04')
    const week = await table('Woche 1 · 04.01. bis 08.01.2027')
    const shown = rows(week)
    expect(shown[0]).toEqual(['Mo 04.01.', '07:26 – 12:01', '12:58 – 17:04', '', '', '8:10', '8:21', '+0:11', ''])
    // By the hour it began, however often somebody stamped out in the morning.
    expect(shown[1].slice(1, 3)).toEqual(['07:28 – 09:0009:20 – 12:00', '13:00 – 17:00'])
    expect(shown[2][4]).toBe('Dreikönigstag, NachmittagFerienVormittag')
    expect(shown[3][7]).toBe('−0:03')
    expect(shown[4][2]).toBe('ab 12:59Gehen fehlt')
    expect(shown[5]).toEqual(['40:50', '42:12', '+1:22', ''])
    expect(within(week).getAllByRole('row')).toHaveLength(7)
    expect(within(week).getByText('07:26 – 12:01').parentElement).toHaveAttribute('title', 'Kommen: Handy · Gehen: PC')
  })

  it('shows a correction with both times, who, when and why', async () => {
    install()
    open('?from=2027-01-04')
    const week = await table(/^Woche 1/)
    expect(rows(week)[3][4]).toBe('07:31 – 12:00 korrigiert auf 07:10 – 12:00 von Urs Brunner am Fr 08.01.Begründung: Panne auf der A1')
  })

  it('gives the buttons the day allows, and says who corrects the others', async () => {
    install()
    open('?from=2027-01-04')
    const week = await table(/^Woche 1/)
    expect(within(week).getAllByRole('button').map((button) => button.getAttribute('aria-label'))).toEqual(['Gehen nachtragen: Fr 08.01.2027'])
    expect(screen.getByText(/Vergangene Tage korrigiert Ihr Vorgesetzter/)).toBeInTheDocument()
  })

  it('shows this week with today still running: no difference, nothing worked ahead', async () => {
    install()
    open()
    const week = await table('Woche 2 · 11.01. bis 15.01.2027')
    await waitFor(() => expect(rows(week)[0].slice(5, 8)).toEqual(['8:10', '3:26', '']))
    expect(rows(week)[1].slice(5, 8)).toEqual(['8:10', '–', ''])
    expect(screen.queryByText(/Vergangene Tage korrigiert/)).not.toBeInTheDocument()
  })

  it('moves by weeks and months, and keeps the period in the address', async () => {
    const december = Array.from({ length: 31 }, (_, index) => aDay(`2026-12-${String(index + 1).padStart(2, '0')}`))
    const backend = install({ days: { '2027-01-01..2027-01-31': personDays(WEEK, { ...TOTAL, throughDay: '2027-01-10' }), '2026-12-01..2026-12-31': personDays(december) } })
    open()
    await table(/^Woche 2/)
    await userEvent.click(screen.getByRole('button', { name: 'Vorherige Woche' }))
    await table(/^Woche 1/)
    await userEvent.click(screen.getByRole('radio', { name: 'Monat' }))
    const month = await table('Januar 2027')
    expect(within(month).getByRole('rowheader')).toHaveTextContent('Monat bis So 10.01.')
    await userEvent.click(screen.getByRole('button', { name: 'Vorheriger Monat' }))
    await table('Dezember 2026')
    expect(screen.getByTestId('address')).toHaveTextContent('?from=2026-12-31&view=month')
    // Who turns the pages is at work: only today, read again by itself, leaves an idle session idle.
    const { [`${TODAY}..${TODAY}`]: itself, ...opened } = readsOf(backend)
    expect(itself).toBe('poll')
    expect(Object.keys(opened)).toHaveLength(4)
    expect(Object.values(opened)).toEqual([null, null, null, null])
  })

  it('says that no hours are entered, and that the days could not be read', async () => {
    const unknown = { targetMinutes: null, actualMinutes: null, differenceMinutes: null, stamps: false, hours: [] }
    install({ day: aDay(TODAY, unknown), days: { '2027-01-11..2027-01-17': personDays([aDay(TODAY, unknown), aDay('2027-01-12', unknown)]) } })
    const view = open()
    expect(await screen.findByText(t('worktime.days.hoursUnknown'))).toBeInTheDocument()
    view.unmount()
    install({ extra: [{ method: 'GET', match: DAYS, handler: () => status(500, { error: { code: 'internal_error', message: 'x', details: {} } }) }] })
    open()
    expect(await screen.findByText(t('worktime.days.loadError'))).toBeInTheDocument()
  })

  it.each([
    ['fr', 'Semaine 1 · du 04.01. au 08.01.2027', 'Départ manquant', '07:31 – 12:00 corrigé en 07:10 – 12:00 par Urs Brunner, ven 08.01.Motif : Panne auf der A1'],
    ['it', 'Settimana 1 · da 04.01. a 08.01.2027', 'Uscita mancante', '07:31 – 12:00 corretto in 07:10 – 12:00 da Urs Brunner, ven 08.01.Motivo: Panne auf der A1'],
    ['en', 'Week 1 · 04.01. to 08.01.2027', 'Clock-out missing', '07:31 – 12:00 corrected to 07:10 – 12:00 by Urs Brunner, Fri 08.01.Reason: Panne auf der A1'],
  ])('speaks %s', async (language, heading, missing, corrected) => {
    await i18n.changeLanguage(language)
    install()
    open('?from=2027-01-04')
    const week = await table(heading)
    expect(within(week).getByText(missing)).toBeInTheDocument()
    expect(rows(week)[3][4]).toBe(corrected)
  })
})

describe('the day a notification leads to', () => {
  it('is opened in its week, marked and in sight, with the reason', async () => {
    const intoView = vi.fn()
    Element.prototype.scrollIntoView = intoView
    install()
    open('?day=2027-01-07')
    const week = await table(/^Woche 1/)
    const row = within(week).getAllByRole('row').find((candidate) => candidate.getAttribute('aria-current') === 'date')!
    expect(row).toHaveTextContent(/^Do 07\.01\..*Panne auf der A1/)
    expect(intoView.mock.contexts).toContain(row)
    await userEvent.click(screen.getByRole('button', { name: 'Nächste Woche' }))
    await table(/^Woche 2/)
    expect(screen.getByTestId('address')).toHaveTextContent('?from=2027-01-11')
    Reflect.deleteProperty(Element.prototype, 'scrollIntoView')
  })

  it('is this week when the address names no day', async () => {
    install()
    open('?day=2027-02-31')
    expect(await table(/^Woche 2/)).toBeInTheDocument()
  })

  it("is opened on the phone's page too", async () => {
    const backend = install({ days: { '2027-01-07..2027-01-07': personDays([WEEK[3]]) } })
    open('?day=2027-01-07', <PhoneTimePage />)
    const card = await screen.findByRole('region', { name: 'Do 07.01.2027' })
    await waitFor(() => expect(card).toHaveTextContent(/07:10 – 12:00.*Begründung: Panne auf der A1.*8:07.*Unbezahlte Pausen/))
    expect(readsOf(backend)['2027-01-07..2027-01-07']).toBeNull()
  })
})

describe('«Korrigieren»', () => {
  it("corrects today's «Kommen» and leaves the «Gehen» open, no reason asked", async () => {
    const backend = install({ extra: [{ method: 'POST', match: CORRECTIONS, handler: () => today() }] })
    open()
    await userEvent.click(await action('worktime.days.correct', 'Mo 11.01.2027'))
    const dialog = await dialogNamed('Mo 11.01.2027 korrigieren')
    await save(dialog)
    expect(await within(dialog).findByText('Keine Änderungen')).toBeInTheDocument()
    enterTime(field(dialog, 'shell.stamp.times.come'), '07:20')
    // Today is not over: nobody has left after its midnight.
    expect(within(dialog).queryByRole('checkbox')).not.toBeInTheDocument()
    enterTime(field(dialog, 'shell.stamp.times.go'), '06:00')
    expect(await within(dialog).findByText('Das liegt vor dem Kommen um 07:20.')).toBeInTheDocument()
    enterTime(field(dialog, 'shell.stamp.times.go'), '')
    const before = backend.callsTo(DAYS, 'GET').length
    await save(dialog)
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    const [sent] = backend.callsTo(CORRECTIONS, 'POST')
    expect(sent.path).toContain(`/presences/p-${TODAY}-07:28/`)
    expect(sent.body).toEqual({ startedAt: '2027-01-11T07:20:00+01:00', endedAt: null, reason: null })
    expect(sent.headers.get('If-Match')).toBe('2')
    expect(sent.headers.get('Idempotency-Key')).toBeTruthy()
    await waitFor(() => expect(backend.callsTo(DAYS, 'GET').length).toBeGreaterThan(before))
  })

  it("asks a manager for the reason and which time, and says the server's refusal", async () => {
    const may = { ...NO_MAY, correct: true, correctNeedsReason: true }
    const monday = aDay('2027-01-04', { presences: [presence('2027-01-04', '07:26', '12:01', { may }), presence('2027-01-04', '12:58', '17:04', { may })] })
    const backend = install({
      days: { '2027-01-04..2027-01-10': personDays([monday]) },
      extra: [{ method: 'POST', match: CORRECTIONS, handler: () => status(409, { error: { code: 'conflict', message: 'x', details: { reason: 'worktime_presence_overlaps' } } }) }],
    })
    open('?from=2027-01-04')
    await userEvent.click(await action('worktime.days.correct', 'Mo 04.01.2027'))
    const dialog = await dialogNamed('Mo 04.01.2027 korrigieren')
    await userEvent.click(within(dialog).getByRole('radio', { name: '12:58 – 17:04' }))
    enterTime(field(dialog, 'shell.stamp.times.go'), '01:00')
    await userEvent.type(field(dialog, 'worktime.reason'), 'Stau')
    await save(dialog)
    expect(await within(dialog).findByText('Das liegt vor dem Kommen um 12:58. War es am nächsten Tag?')).toBeInTheDocument()
    expect(within(dialog).getByText(t('apiRefusal.reasons.worktime_reason_too_short'))).toBeInTheDocument()
    expect(backend.callsTo(CORRECTIONS, 'POST')).toHaveLength(0)
    await userEvent.click(within(dialog).getByRole('checkbox', { name: 'Erst am nächsten Tag' }))
    await userEvent.type(field(dialog, 'worktime.reason'), ' auf der A1')
    await save(dialog)
    expect(await within(dialog).findByRole('alert')).toHaveTextContent('In dieser Zeit ist bereits eine Anwesenheit erfasst.')
    expect(backend.callsTo(CORRECTIONS, 'POST')[0].body).toEqual({
      startedAt: '2027-01-04T12:58:00+01:00', endedAt: '2027-01-05T01:00:00+01:00', reason: 'Stau auf der A1',
    })
  })
})

describe('what is missing', () => {
  it('gives a missing «Gehen» its end from its day and changes nothing else', async () => {
    const backend = install({ extra: [{ method: 'POST', match: CORRECTIONS, handler: () => WEEK[4] }] })
    open('?from=2027-01-04')
    await userEvent.click(await action('worktime.days.giveEnd', 'Fr 08.01.2027'))
    const dialog = await dialogNamed('Gehen fehlt')
    expect(dialog).toHaveTextContent('Am Freitag, 08.01.2027, sind Sie um 12:59 gekommen. Wann sind Sie gegangen?')
    expect(within(dialog).queryByRole('textbox', { name: new RegExp(t('worktime.reason')) })).not.toBeInTheDocument()
    await save(dialog)
    expect(await within(dialog).findByText('Geben Sie ein, wann Sie gegangen sind.')).toBeInTheDocument()
    enterTime(field(dialog, 'shell.stamp.times.go'), '17:00')
    await save(dialog)
    await waitFor(() => expect(backend.callsTo(CORRECTIONS, 'POST')).toHaveLength(1))
    const [sent] = backend.callsTo(CORRECTIONS, 'POST')
    expect(sent.body).toEqual({ startedAt: '2027-01-08T12:59:00+01:00', endedAt: '2027-01-08T17:00:00+01:00', reason: null })
    expect(sent.headers.get('If-Match')).toBe('1')
  })

  it('leaves the other times of the day to correct, and asks for a reason where the day says so', async () => {
    const mayAll = { correct: true, correctNeedsReason: true, complete: true, completeNeedsReason: true }
    const friday = aDay('2027-01-08', {
      presences: [presence('2027-01-08', '07:26', '12:01', { may: mayAll }), presence('2027-01-08', '12:59', null, { id: 'open', endMissing: true, may: mayAll })],
    })
    const backend = install({
      days: { '2027-01-04..2027-01-10': personDays([friday]) },
      extra: [{ method: 'POST', match: CORRECTIONS, handler: () => friday }],
    })
    open('?from=2027-01-04')
    await userEvent.click(await action('worktime.days.correct', 'Fr 08.01.2027'))
    const correcting = await dialogNamed('Fr 08.01.2027 korrigieren')
    expect(within(correcting).getByRole('radio', { name: '07:26 – 12:01' })).toBeChecked()
    await save(correcting, 'common.cancel')
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())

    await userEvent.click(await action('worktime.days.giveEnd', 'Fr 08.01.2027'))
    const dialog = await dialogNamed('Gehen fehlt')
    enterTime(field(dialog, 'shell.stamp.times.go'), '17:00')
    await save(dialog)
    expect(await within(dialog).findByText(t('apiRefusal.reasons.worktime_reason_too_short'))).toBeInTheDocument()
    expect(backend.callsTo(CORRECTIONS, 'POST')).toHaveLength(0)
    await userEvent.type(field(dialog, 'worktime.reason'), 'Vergessen')
    await save(dialog)
    await waitFor(() => expect(backend.callsTo(CORRECTIONS, 'POST')).toHaveLength(1))
    expect(backend.callsTo(CORRECTIONS, 'POST')[0].body).toMatchObject({ endedAt: '2027-01-08T17:00:00+01:00', reason: 'Vergessen' })
  })

  it('adds a time nobody stamped today, still running', async () => {
    const backend = install({ day: today({ presences: [], actualMinutes: 0 }), extra: [{ method: 'POST', match: PRESENCES, handler: () => today() }] })
    open()
    await userEvent.click(await action('worktime.days.add', 'Mo 11.01.2027'))
    const dialog = await dialogNamed('Zeit nachtragen, Mo 11.01.2027')
    enterTime(field(dialog, 'shell.stamp.times.come'), '07:30')
    await save(dialog, 'worktime.days.add')
    await waitFor(() => expect(backend.callsTo(PRESENCES, 'POST')).toHaveLength(1))
    expect(backend.callsTo(PRESENCES, 'POST')[0].body).toEqual({ startedAt: '2027-01-11T07:30:00+01:00', endedAt: null, reason: null })
  })

  it('needs the end and the reason of an earlier day', async () => {
    const backend = install({ days: { '2027-01-04..2027-01-10': personDays([aDay('2027-01-04', { may: { add: true, addNeedsReason: true } })]) } })
    open('?from=2027-01-04')
    await userEvent.click(await action('worktime.days.add', 'Mo 04.01.2027'))
    const dialog = await dialogNamed('Zeit nachtragen, Mo 04.01.2027')
    enterTime(field(dialog, 'shell.stamp.times.come'), '07:30')
    await save(dialog, 'worktime.days.add')
    expect(await within(dialog).findByText('Geben Sie ein, wann Sie gegangen sind.')).toBeInTheDocument()
    expect(within(dialog).getByText(t('apiRefusal.reasons.worktime_reason_too_short'))).toBeInTheDocument()
    expect(backend.callsTo(PRESENCES, 'POST')).toHaveLength(0)
  })
})
