// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { WorktimeDayRead } from '../../../api/types'
import i18n from '../../../i18n'
import { ALL_ENTITLEMENTS, ALL_GATED_CAPABILITIES, installFakeBackend, status, type FakeRoute } from '../../../test/fakeBackend'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { aBreak, aDay, NO_MAY, personDays, presence } from '../test/dayFixtures'
import { PhoneTimePage } from './PhoneTimePage'
import { TimePage } from './TimePage'

// KAN-1878 — the breaks of a day: in the line of today, the column «Pausen» and on the phone (Z.04, Z.13).

const TODAY = '2027-01-11'
const MARKS = /\/worktime\/people\/marco\/days\/[^/]+\/breaks\/[^/]+$/
const DAYS = /\/worktime\/people\/marco\/days$/
const MAY = { mark: true }
const znueni = aBreak({ may: MAY })
const lunch = aBreak({ breakId: 'b-2', name: 'Mittag', startsAt: '12:00:00', endsAt: '13:00:00', minutes: 0 })
const BY_MARCO = { byName: 'Marco Bianchi', at: '2027-01-11T10:14:00Z' }

const today = (extra: Partial<WorktimeDayRead> = {}) =>
  aDay(TODAY, { actualMinutes: 206, presences: [presence(TODAY, '07:28', null, { may: NO_MAY })], breaks: [znueni, lunch], ...extra })

/** The server's day, which a mark changes. `week`: the days of last week. */
function install({ day = today(), week = [], extra = [] }: { day?: WorktimeDayRead; week?: WorktimeDayRead[]; extra?: FakeRoute[] } = {}) {
  let now = day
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
      match: /\/worktime\/my-stamp$/,
      handler: () => ({ stamps: true, open: { id: 'p', startedAt: '2027-01-11T06:28:00Z' }, missing: [], noticeDue: false, hoursToday: [] }),
    },
    { method: 'GET', match: DAYS, handler: ({ params }) => personDays(params.get('from') === '2027-01-04' ? week : [now]) },
    {
      method: 'PUT',
      match: MARKS,
      handler: ({ pathname, body }) => {
        const { taken } = body as { taken: boolean }
        now = { ...now, actualMinutes: taken ? 206 : 226, breaks: now.breaks.map((rest) => (pathname.endsWith(rest.breakId) ? { ...rest, taken, mark: BY_MARCO } : rest)) }
        return now
      },
    },
  ])
}

const openDesk = (search = '') => renderWithProviders(<TimePage />, { route: `/time${search}` })
const openPhone = () => renderWithProviders(<PhoneTimePage />, { route: '/my-time' })
const bar = () => screen.findByRole('region', { name: 'Heute' })
const drawn = (inside: HTMLElement, name: string) =>
  [...inside.querySelectorAll<HTMLElement>(`[data-today="${name}"]`)].map(({ style }) => [style.left, style.width].map((length) => Math.round(parseFloat(length) * 10) / 10))
const line = async (day: string) => within(await screen.findByRole('row', { name: new RegExp(`^${day}`) }))
const breaksOf = async (day: string) => (await line(day)).getAllByRole('cell')[3]
const puts = (backend: ReturnType<typeof install>) => backend.callsTo(MARKS, 'PUT').map(({ path, body }) => [path.replace(/^.*\/days\//, ''), body])

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['Date'], now: new Date('2027-01-11T10:14:00Z') })
})
afterEach(async () => {
  vi.useRealTimers()
  await i18n.changeLanguage('de')
})

describe('the line of today', () => {
  it('hatches a break as far as the person was present, and leaves the one ahead grey', async () => {
    // From 06:58 to 17:30, 632 minutes: 09:00 lies at 19.3 %, 12:00 at 47.8 %.
    install()
    const view = openDesk()
    expect(drawn(await bar(), 'break')).toEqual([[19.3, 3.2], [47.8, 9.5]])
    expect(drawn(await bar(), 'taken')).toEqual([[19.3, 3.2]])
    expect([...(await bar()).querySelectorAll('[data-today="name"]')].map((name) => name.textContent)).toEqual(['Znüni', 'Mittag'])
    view.unmount()
    install({ day: today({ presences: [presence(TODAY, '09:10', null)], breaks: [aBreak({ minutes: 10 })] }) })
    openDesk()
    expect(drawn(await bar(), 'taken')).toEqual([[20.6, 1.6]])
  })

  it('draws no break that lies far outside the day', async () => {
    install({ day: today({ breaks: [znueni, aBreak({ breakId: 'b-3', name: 'Nacht', startsAt: '22:00:00', endsAt: '22:20:00', minutes: 0 })] }) })
    openDesk()
    expect(drawn(await bar(), 'break')).toEqual([[19.3, 3.2]])
  })

  it('marks the only break so far with one tap, and the sum follows', async () => {
    const backend = install()
    openDesk()
    await userEvent.click(await screen.findByRole('button', { name: 'Pause nicht gemacht' }))
    await waitFor(async () => expect(await bar()).toHaveTextContent('3:46'))
    expect(puts(backend)).toEqual([[`${TODAY}/breaks/b-1`, { taken: false }]])
    expect(drawn(await bar(), 'taken')).toEqual([])
    // Nothing is left to mark, and the button does not turn into its opposite under the finger.
    expect(within(await bar()).queryByRole('button')).not.toBeInTheDocument()
    expect(await breaksOf('Mo 11.01.')).toHaveTextContent('Znüni nicht gemacht')
  })

  it('asks which one when there were several', async () => {
    const backend = install({ day: today({ breaks: [znueni, { ...lunch, minutes: 5, may: MAY }] }) })
    openDesk()
    await userEvent.click(await screen.findByRole('button', { name: 'Pause nicht gemacht' }))
    expect(puts(backend)).toEqual([])
    expect((await screen.findAllByRole('menuitem')).map((item) => item.textContent)).toEqual(['Znüni 09:00 bis 09:20', 'Mittag 12:00 bis 13:00'])
    await userEvent.click(screen.getByRole('menuitem', { name: /^Mittag/ }))
    await waitFor(() => expect(puts(backend)).toEqual([[`${TODAY}/breaks/b-2`, { taken: false }]]))
  })

  it('has no button where the server allows none', async () => {
    install({ day: today({ breaks: [aBreak(), lunch] }) })
    openDesk()
    expect(within(await bar()).queryByRole('button')).not.toBeInTheDocument()
  })

  it("says the server's refusal and reads the day again", async () => {
    const backend = install({ extra: [{ method: 'PUT', match: MARKS, handler: () => status(409, { error: { code: 'conflict', message: 'x', details: { reason: 'worktime_break_not_in_day' } } }) }] })
    openDesk()
    const button = await screen.findByRole('button', { name: 'Pause nicht gemacht' })
    const before = backend.callsTo(DAYS, 'GET').length
    await userEvent.click(button)
    expect(await within(await bar()).findByRole('alert')).toHaveTextContent(i18n.t('apiRefusal.reasons.worktime_break_not_in_day'))
    await waitFor(() => expect(backend.callsTo(DAYS, 'GET').length).toBeGreaterThan(before))
  })
})

describe('the column «Pausen»', () => {
  const MARK = { byName: 'Urs Brunner', at: '2027-01-06T08:00:00Z' }
  const WEEK = [
    aDay('2027-01-04', { breaks: [aBreak(), lunch] }),
    aDay('2027-01-05', { actualMinutes: 543, breaks: [aBreak({ taken: false, mark: MARK, may: MAY })] }),
    aDay('2027-01-06', { breaks: [aBreak({ minutes: 10, countsAsWorkingTime: true })] }),
    aDay('2027-01-07', { actualMinutes: 575, shortBreak: { requiredMinutes: 60, restMinutes: 20 } }),
    aDay('2027-01-08', { breaks: [aBreak({ name: 'Kaffeepause Werkstatt', taken: false, mark: { byName: 'Marco Bianchi', at: '2026-12-30T08:00:00Z' } })] }),
  ]

  it('says what was taken, how long, what was not and what is paid, and who said so in «Notiz»', async () => {
    install({ week: WEEK })
    openDesk('?from=2027-01-04')
    // «Mittag», which the person stamped out for, is the gap between the times.
    expect((await breaksOf('Mo 04.01.')).textContent).toBe('Znüni 0:20')
    expect((await breaksOf('Di 05.01.')).textContent).toBe('Znüni nicht gemachtDoch gemacht')
    expect((await breaksOf('Mi 06.01.')).textContent).toBe('Znüni 0:10, bezahlt')
    expect((await breaksOf('Fr 08.01.')).textContent).toBe('Kaffeepause WerkstattNicht gemacht')
    const note = async (day: string) => (await line(day)).getAllByRole('cell')[4].textContent
    expect(await note('Di 05.01.')).toBe('Znüni nicht gemacht, eingetragen von Urs Brunner am Mi 06.01.')
    expect(await note('Fr 08.01.')).toBe('Kaffeepause Werkstatt nicht gemacht, eingetragen von Marco Bianchi am Mi 30.12.2026')
    expect(screen.getByText(/Eine nicht gemachte Pause zählt beim Ist als Arbeitszeit\./)).toBeInTheDocument()
  })

  it("gives the Labour Act's hint with both figures", async () => {
    install({ week: WEEK })
    openDesk('?from=2027-01-04')
    expect((await line('Do 07.01.')).getByText('Pause kürzer als gesetzlich vorgesehen: 0:20 statt 1:00')).toBeInTheDocument()
    expect(screen.getAllByText(/gesetzlich/)).toHaveLength(1)
  })

  it('takes a mark back', async () => {
    const backend = install({ week: WEEK })
    openDesk('?from=2027-01-04')
    await userEvent.click(await screen.findByRole('button', { name: 'Doch gemacht: Znüni, Di 05.01.2027' }))
    await waitFor(() => expect(puts(backend)).toEqual([['2027-01-05/breaks/b-1', { taken: true }]]))
  })

  it.each([
    ['fr', 'Znüni : non prisePause prise', 'Pause plus courte que ne le prévoit la loi : 0:20 au lieu de 1:00'],
    ['it', 'Znüni: non fattaPausa fatta', 'Pausa più breve di quanto prevede la legge: 0:20 invece di 1:00'],
    ['en', 'Znüni not takenTaken after all', 'Break shorter than the law provides for: 0:20 instead of 1:00'],
  ])('speaks %s', async (language, marked, hint) => {
    await i18n.changeLanguage(language)
    install({ week: WEEK })
    openDesk('?from=2027-01-04')
    expect(await screen.findByText(hint)).toBeInTheDocument()
    expect(screen.getAllByRole('row')[2].querySelector('[data-breaks]')).toHaveTextContent(marked)
  })
})

describe('the phone', () => {
  it('names the break with its time, and marks it and takes it back', async () => {
    const backend = install()
    openPhone()
    const card = await bar()
    expect(await within(card).findByText('Znüni 09:00 bis 09:20')).toBeInTheDocument()
    expect(card).not.toHaveTextContent('Mittag')
    await userEvent.click(within(card).getByRole('button', { name: 'Nicht gemacht: Znüni, Mo 11.01.2027' }))
    await userEvent.click(await within(card).findByRole('button', { name: 'Doch gemacht: Znüni, Mo 11.01.2027' }))
    await within(card).findByRole('button', { name: /^Nicht gemacht/ })
    expect(puts(backend)).toEqual([[`${TODAY}/breaks/b-1`, { taken: false }], [`${TODAY}/breaks/b-1`, { taken: true }]])
    expect(card).toHaveTextContent('Znüni doch gemacht, eingetragen von Marco Bianchi am Mo 11.01.')
  })

  it('says how much of it fell into the time present, and the hint', async () => {
    install({ day: today({ breaks: [aBreak({ minutes: 10 })], shortBreak: { requiredMinutes: 30, restMinutes: 10 } }) })
    openPhone()
    const card = await bar()
    expect(await within(card).findByText('Znüni 09:00 bis 09:20, davon 0:10')).toBeInTheDocument()
    expect(card).toHaveTextContent('Pause kürzer als gesetzlich vorgesehen: 0:10 statt 0:30')
    expect(within(card).queryByRole('button', { name: /gemacht/ })).not.toBeInTheDocument()
  })
})
