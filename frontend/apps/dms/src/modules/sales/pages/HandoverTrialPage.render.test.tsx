// @vitest-environment jsdom
import { act, screen } from '@testing-library/react'
import { Route, Routes } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { installFakeBackend, status, type FakeHandler } from '../../../test/fakeBackend'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { HandoverTrialPage } from './HandoverTrialPage'

// KAN-1777 — who sees the trial page: behind the sign-in like every screen, and open without an
// answer from the server, which is what the trial is about.
vi.mock('../handoverTrial/useHandoverTrial', () => ({
  useHandoverTrial: () => ({
    samples: [], storage: { lasting: null }, steps: {}, offlineReady: true, submitting: false, problem: null, answersWaiting: false,
  }),
}))

const noAnswer: FakeHandler = () => {
  throw new TypeError('Failed to fetch')
}

function openWith(session?: FakeHandler) {
  installFakeBackend(session ? [{ method: 'GET', match: /\/auth\/me$/, handler: session }] : [])
  renderWithProviders(
    <Routes>
      <Route path="/handover-trial" element={<HandoverTrialPage />} />
      <Route path="/login" element={<p>the sign-in</p>} />
      <Route path="/" element={<p>the dashboard</p>} />
    </Routes>,
    { route: '/handover-trial' },
  )
}

describe('the handover trial page', () => {
  afterEach(() => void vi.useRealTimers())

  it('opens for a signed-in user, with the five steps', async () => {
    openWith()
    expect(await screen.findByRole('heading', { level: 1, name: 'Test: Übergabe ohne Empfang' })).toBeInTheDocument()
    expect(screen.getAllByRole('radiogroup')).toHaveLength(5)
  })

  it('opens without reception, when nobody can say who is signed in', async () => {
    openWith(noAnswer)
    expect(await screen.findByText('Auf diesem Telefon ist kein Muster gespeichert.')).toBeInTheDocument()
  })

  it('stays open when a hanging request is given up long after', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
    let asked = 0
    openWith(() => (asked++ === 0 ? status(503, null) : new Promise(() => {})))
    // Reading the first answer takes real time, during which this clock stands still.
    while (asked < 2) await act(() => new Promise<void>((resolve) => void setImmediate(resolve)))
    for (let n = 0; n < 5; n++) await act(async () => void (await vi.advanceTimersByTimeAsync(1_000)))
    expect(screen.getByText('Auf diesem Telefon ist kein Muster gespeichert.')).toBeInTheDocument()
    for (let n = 0; n < 5; n++) await act(async () => void (await vi.advanceTimersByTimeAsync(10_000)))
    expect(asked).toBe(2)
    expect(screen.getByText('Auf diesem Telefon ist kein Muster gespeichert.')).toBeInTheDocument()
  })

  it('leads to the sign-in when the server says the session has ended', async () => {
    openWith(() => status(401, { error: { code: 'unauthorized', message: '', details: null } }))
    expect(await screen.findByText('the sign-in')).toBeInTheDocument()
  })

  it('is not there for a Betrieb without Sales', async () => {
    openWith(() => ({
      user: { id: 'u', accessRoles: ['aftersales'] }, activeDealership: { id: 'd', legalName: 'D', status: 'active' },
      memberships: [], entitlements: ['aftersales'],
    }))
    expect(await screen.findByText('the dashboard')).toBeInTheDocument()
  })
})
