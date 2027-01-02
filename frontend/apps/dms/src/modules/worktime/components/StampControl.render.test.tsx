// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, screen, waitFor, within } from '@testing-library/react'
import { QueryClient } from '@tanstack/react-query'
import userEvent from '@testing-library/user-event'
import type { WorktimeStampState } from '../../../api/types'
import i18n from '../../../i18n'
import { enterTime } from '../../../test/enterDate'
import { ALL_GATED_CAPABILITIES, installFakeBackend, status, type FakeRoute } from '../../../test/fakeBackend'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { offerOf } from '../myStamp'
import { StampControl } from './StampControl'

// KAN-1876: «Kommen» / «Gehen» in the top bar.

const STATE: WorktimeStampState = { stamps: true, open: null, missing: [], noticeDue: false, hoursToday: [] }
const PATH = /\/worktime\/my-stamp$/
// 07:28 in Zurich, in winter.
const CAME = '2027-01-11T06:28:00Z'
const OPEN = { id: 'presence-1', startedAt: CAME }

const session = (over: Record<string, unknown> = {}): FakeRoute => ({
  method: 'GET',
  match: /\/auth\/me$/,
  handler: () => ({
    user: { id: 'user-1', firstName: 'Marco', lastName: 'Frei', email: 'marco@example.ch', accessRoles: ['aftersales'] },
    activeDealership: { id: 'd-1', legalName: 'Garage Nord AG', status: 'active' },
    memberships: [{ id: 'd-1', legalName: 'Garage Nord AG' }],
    entitlements: ['aftersales'],
    writableCapabilities: ALL_GATED_CAPABILITIES,
    ...over,
  }),
})

/** A server that holds one person's day: a tap there is the answer here. */
function server(
  state: Partial<WorktimeStampState> = {},
  stamped?: () => unknown,
  session_ = session(),
  extra: (held: { state: WorktimeStampState }) => FakeRoute[] = () => [],
  shape: 'bar' | 'phone' = 'bar',
) {
  const held = { state: { ...STATE, ...state } }
  const backend = installFakeBackend([
    session_,
    ...extra(held),
    { method: 'GET', match: PATH, handler: () => held.state },
    {
      method: 'POST',
      match: PATH,
      handler: (req) => {
        if (stamped) return stamped()
        const come = (req.body as { direction: string }).direction === 'come'
        held.state = { ...held.state, open: come ? OPEN : null }
        return { written: true, presence: { ...OPEN, endedAt: come ? null : '2027-01-11T16:05:00Z' }, state: held.state }
      },
    },
  ])
  renderWithProviders(<StampControl shape={shape} />)
  return { ...backend, held }
}

const come = () => screen.findByRole('button', { name: 'Kommen' })
const go = () => screen.findByRole('button', { name: 'Gehen · da seit 07:28' })
const told = () => document.querySelector('[data-stamp-told]')
const lookAgain = () => act(async () => void window.dispatchEvent(new Event('visibilitychange')))

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['Date'], now: new Date('2027-01-11T10:14:00Z') })
})
afterEach(async () => {
  vi.unstubAllGlobals()
  vi.useRealTimers()
  await i18n.changeLanguage('de')
})

describe('StampControl in the top bar (KAN-1876)', () => {
  it('stamps «Kommen» from the desktop, says since when, and asks nothing more than the direction', async () => {
    const backend = server()
    await userEvent.click(await come())
    expect(await go()).toHaveTextContent('Gehen 07:28') // the short words of a window under 1440 px
    expect(backend.callsTo(PATH, 'POST').map((call) => call.body)).toEqual([{ direction: 'come', source: 'desktop', presenceId: null }])
    expect(told()).toHaveTextContent('Kommen um 07:28 gestempelt.')
  })

  it('ends the presence it shows, the one begun on the phone', async () => {
    const backend = server({ open: OPEN })
    await userEvent.click(await go())
    await come()
    expect(backend.callsTo(PATH, 'POST').map((call) => call.body)).toEqual([{ direction: 'go', source: 'desktop', presenceId: 'presence-1' }])
    expect(told()).toHaveTextContent('Gehen um 17:05 gestempelt.')
  })

  it('takes the second tap of a double tap for no «Gehen»', async () => {
    const backend = server()
    await userEvent.click(await come())
    await userEvent.click(await go())
    expect(backend.callsTo(PATH, 'POST')).toHaveLength(1)
    vi.setSystemTime(Date.now() + 2000)
    await userEvent.click(await go())
    await come()
    expect(backend.callsTo(PATH, 'POST')).toHaveLength(2)
  })

  it('sees a stamp made elsewhere once the window is looked at again, and takes a press begun meanwhile for nothing', async () => {
    const backend = server()
    await come()
    backend.held.state = { ...STATE, open: OPEN }
    await lookAgain()
    await userEvent.click(await go())
    expect(backend.callsTo(PATH, 'POST')).toHaveLength(0)
  })

  it("offers no «Gehen» for yesterday's presence: not when drawn, and not when midnight passed over an open tab", async () => {
    expect(offerOf({ ...STATE, open: OPEN }, new Date('2027-01-11T22:59:00Z'))).toMatchObject({ direction: 'go' })
    expect(offerOf({ ...STATE, open: OPEN }, new Date('2027-01-11T23:00:00Z'))).toEqual({ direction: 'come' })

    const backend = server({ open: OPEN })
    const stale = await go()
    vi.setSystemTime(new Date('2027-01-12T06:30:00Z'))
    backend.held.state = { ...STATE, missing: [{ ...OPEN, day: '2027-01-11', version: 1 }] }
    await userEvent.click(stale)
    await come()
    expect(backend.callsTo(PATH, 'POST')).toHaveLength(0)
  })

  it('says a refusal at the button, even the one that takes the button away', async () => {
    const backend = server({}, () => {
      backend.held.state = { ...STATE, stamps: false }
      return status(409, { error: { code: 'conflict', message: 'x', details: { reason: 'worktime_person_does_not_stamp' } } })
    })
    await userEvent.click(await come())
    expect(await screen.findByRole('alert')).toHaveTextContent(i18n.t('apiRefusal.reasons.worktime_person_does_not_stamp'))
    await waitFor(() => expect(screen.queryByRole('button', { name: 'Kommen' })).not.toBeInTheDocument())
    expect(screen.getByRole('alert')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: i18n.t('common.dismiss') }))
    await waitFor(() => expect(screen.queryByRole('alert')).not.toBeInTheDocument())
  })

  it('reads again after an answer that never came: the stamp may have been written', async () => {
    const backend = server({}, () => {
      backend.held.state = { ...STATE, open: OPEN }
      return status(500)
    })
    await userEvent.click(await come())
    expect(await go()).toBeInTheDocument()
    expect(screen.getByRole('alert')).toBeInTheDocument()
  })

  it('refreshes the days beside it and leaves its own answer standing', async () => {
    const invalidate = vi.spyOn(QueryClient.prototype, 'invalidateQueries')
    const backend = server()
    await userEvent.click(await come())
    await go()
    expect(invalidate.mock.calls.some(([filters]) => JSON.stringify(filters?.queryKey) === '["working-time","d-1"]')).toBe(true)
    expect(backend.callsTo(PATH, 'GET')).toHaveLength(1)
    invalidate.mockRestore()
  })

  it('asks as a background request, so an unattended tab still idles out', async () => {
    const backend = server()
    await come()
    expect(backend.callsTo(PATH, 'GET')[0].headers.get('X-DMS-Background')).toBe('poll')
    expect(backend.callsTo(PATH, 'GET')[0].path).toContain('/dealerships/d-1/')
  })

  it('is not drawn for who does not stamp', async () => {
    const backend = server({ stamps: false })
    await waitFor(() => expect(backend.callsTo(PATH, 'GET')).toHaveLength(1))
    expect(screen.queryByRole('button')).not.toBeInTheDocument()
  })

  it('still ends an open presence of somebody whose pattern stopped stamping', async () => {
    server({ stamps: false, open: OPEN })
    expect(await go()).toBeInTheDocument()
  })

  it.each([
    ['a role that writes no time of its own', { writableCapabilities: [] }],
    ["Nexotec's staff", { user: { id: 'user-1', firstName: 'N', lastName: 'S', accessRoles: ['platform_admin'] } }],
    ['a Betrieb that is being set up', { activeDealership: { id: 'd-1', legalName: 'Garage Nord AG', status: 'pending_onboarding' } }],
    ['a session that owes its second factor', { mfaEnrolmentRequired: true }],
  ])('is not even asked for %s', async (_who, over) => {
    const backend = server({}, undefined, session(over))
    await waitFor(() => expect(backend.callsTo(/\/auth\/me$/)).toHaveLength(1))
    await act(async () => {})
    expect(backend.callsTo(PATH)).toHaveLength(0)
    expect(screen.queryByRole('button')).not.toBeInTheDocument()
  })

  it.each([
    ['fr', 'Arrivée', 'Départ · présent depuis 07:28'],
    ['it', 'Entrata', 'Uscita · presente dalle 07:28'],
    ['en', 'Clock in', 'Clock out · in since 07:28'],
  ])('speaks %s', async (language, comes, goes) => {
    await i18n.changeLanguage(language)
    server()
    await userEvent.click(await screen.findByRole('button', { name: comes }))
    expect(await screen.findByRole('button', { name: goes })).toBeInTheDocument()
  })
})

describe('after «Kommen» (KAN-1876)', () => {
  const missing = (day: string, version: number) => ({ id: `missing-${day}`, day, startedAt: `${day}T11:59:00Z`, version })
  const NOTICE = /\/worktime\/my-stamp\/notice$/
  const CORRECTIONS = /\/worktime\/presences\/[^/]+\/corrections$/
  const dialogNamed = (key: string) => screen.findByRole('dialog', { name: i18n.t(key) })
  const press = async (dialog: HTMLElement, key: string) => userEvent.click(within(dialog).getByRole('button', { name: i18n.t(key) }))
  const noDialog = () => waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())

  it('stamps first, then asks for each missing «Gehen», the latest first', async () => {
    const backend = server({ missing: [missing('2027-01-08', 1), missing('2027-01-06', 3)] }, undefined, session(), () => [
      { method: 'POST', match: CORRECTIONS, handler: () => ({}) },
    ])
    await come()
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    await userEvent.click(await come())
    const first = await dialogNamed('shell.stamp.missing.title')
    // The stamp is written already: the question stands in nobody's way.
    expect(backend.callsTo(PATH, 'POST')).toHaveLength(1)
    expect(first).toHaveTextContent('Am Freitag, 08.01.2027, sind Sie um 12:59 gekommen. Wann sind Sie gegangen?')
    enterTime(within(first).getByRole('textbox'), '02:00')
    await userEvent.click(within(first).getByRole('checkbox'))
    await press(first, 'common.save')
    expect(await screen.findByText(/Am Mittwoch, 06\.01\.2027/)).toBeInTheDocument()
    const [sent] = backend.callsTo(CORRECTIONS, 'POST')
    expect(sent.path).toContain('/presences/missing-2027-01-08/')
    expect(sent.body).toEqual({ startedAt: '2027-01-08T11:59:00Z', endedAt: '2027-01-09T02:00:00+01:00', reason: null })
    expect(sent.headers.get('If-Match')).toBe('1')
    await press(await dialogNamed('shell.stamp.missing.title'), 'shell.stamp.missing.later')
    await noDialog()
    expect(backend.callsTo(CORRECTIONS, 'POST')).toHaveLength(1)
  })

  it('asks nothing after «Gehen»', async () => {
    const backend = server({ open: OPEN, missing: [missing('2027-01-08', 1)] })
    await userEvent.click(await go())
    await come()
    expect(backend.callsTo(PATH, 'POST')).toHaveLength(1)
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('says once what is recorded, and keeps that it was read', async () => {
    const backend = server({ noticeDue: true }, undefined, session(), (held) => [
      { method: 'POST', match: NOTICE, handler: () => (held.state = { ...held.state, noticeDue: false }) },
    ])
    await userEvent.click(await come())
    const notice = await dialogNamed('shell.stamp.notice.title')
    expect(notice).toHaveTextContent('Nie, wo Ihr Handy ist.')
    expect(notice).toHaveTextContent('Ihre Zeiten sehen Sie, Ihr Vorgesetzter und die Betriebs-Admins.')
    await press(notice, 'shell.stamp.notice.understood')
    await noDialog()
    expect(backend.callsTo(NOTICE, 'POST')).toHaveLength(1)
    expect(await go()).toBeInTheDocument()
  })

  it('stays with the reason when it could not be kept that the notice was read', async () => {
    server({ noticeDue: true }, undefined, session(), () => [{ method: 'POST', match: NOTICE, handler: () => status(500) }])
    await userEvent.click(await come())
    const notice = await dialogNamed('shell.stamp.notice.title')
    await press(notice, 'shell.stamp.notice.understood')
    expect(await within(notice).findByRole('alert')).toHaveTextContent(/\S/)
  })
})

describe('StampControl on the phone (KAN-1876; Z.12, Z.13)', () => {
  const phone = (...rest: [] | [Partial<WorktimeStampState>, (() => unknown)?]) => server(rest[0], rest[1], session(), () => [], 'phone')
  /** What works the window: a finger, or a mouse. */
  const workedBy = (pointer: 'coarse' | 'fine') =>
    vi.stubGlobal('matchMedia', (query: string) => ({
      matches: query === `(pointer: ${pointer})`, media: query, addEventListener: () => {}, removeEventListener: () => {}, addListener: () => {}, removeListener: () => {},
    }))

  it('says what time it is now, stamps, and then since when', async () => {
    workedBy('coarse')
    const backend = phone()
    expect(await come()).toHaveTextContent('KommenMo 11.01. · 11:14')
    await userEvent.click(await come())
    expect(await go()).toHaveTextContent('Gehenda seit 07:28')
    expect(backend.callsTo(PATH, 'POST').map((call) => call.body)).toEqual([{ direction: 'come', source: 'phone', presenceId: null }])
    // The second tap of a double tap.
    await userEvent.click(await go())
    expect(backend.callsTo(PATH, 'POST')).toHaveLength(1)
  })

  it('tells the device and not the screen: a PC that opened the phone’s page is a PC', async () => {
    workedBy('fine')
    const backend = phone()
    await userEvent.click(await come())
    await go()
    expect(backend.callsTo(PATH, 'POST')[0].body).toMatchObject({ source: 'desktop' })
  })

  it('and a phone with the desktop’s bar open is a phone', async () => {
    workedBy('coarse')
    const backend = server()
    await userEvent.click(await come())
    await go()
    expect(backend.callsTo(PATH, 'POST')[0].body).toMatchObject({ source: 'phone' })
  })

  it('says a refusal below the button, even the one that takes it away', async () => {
    const backend = phone({}, () => {
      backend.held.state = { ...STATE, stamps: false }
      return status(409, { error: { code: 'conflict', message: 'x', details: { reason: 'worktime_person_does_not_stamp' } } })
    })
    await userEvent.click(await come())
    expect(await screen.findByRole('alert')).toHaveTextContent(i18n.t('apiRefusal.reasons.worktime_person_does_not_stamp'))
    await waitFor(() => expect(screen.queryByRole('button', { name: 'Kommen' })).not.toBeInTheDocument())
    expect(screen.getByRole('alert')).toBeInTheDocument()
  })
})
