// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, screen, waitFor } from '@testing-library/react'
import { QueryClient } from '@tanstack/react-query'
import userEvent from '@testing-library/user-event'
import type { WorktimeStampState } from '../../../api/types'
import i18n from '../../../i18n'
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
function server(state: Partial<WorktimeStampState> = {}, stamped?: () => unknown, session_ = session()) {
  const held = { state: { ...STATE, ...state } }
  const backend = installFakeBackend([
    session_,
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
  renderWithProviders(<StampControl />)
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
