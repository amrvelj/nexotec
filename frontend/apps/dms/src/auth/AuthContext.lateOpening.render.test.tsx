// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { act, fireEvent, screen, waitFor } from '@testing-library/react'
import { Route, Routes } from 'react-router-dom'
import { useState } from 'react'
import { api } from '../api/client'
import { LoginPage } from '../modules/account/components/LoginPage'
import { InvitationAcceptPage } from '../modules/account/pages/InvitationAcceptPage'
import { ProtectedRoute } from '../shared/routes/ProtectedRoute'
import { ALL_ENTITLEMENTS, installFakeBackend, status, type FakeRoute } from '../test/fakeBackend'
import { renderWithProviders } from '../test/renderWithProviders'
import { useAuth } from './AuthContext'

// KAN-1844 — the page asks «who am I» when it opens (`GET /auth/me`). On staging the server answered a signed-out
// visitor's 401 only after it had accepted their sign-in: the page took it for the end of the new session, and the
// login form came back without a word. What was asked before somebody signed in says nothing about their session.

const PERSON = {
  id: 'user-anna', dealershipId: 'd-1', firstName: 'Anna', lastName: 'Nord', email: 'anna@example.ch', phone: null,
  role: 'service_advisor', accessRoles: ['sales'], isDealerManager: false, employmentStatus: 'active',
  authIdentityId: 'auth-a', status: 'active', version: 1, createdAt: '2026-01-01T00:00:00Z', updatedAt: '2026-01-01T00:00:00Z',
}
const NORD = { id: 'd-1', legalName: 'Garage Nord AG', status: 'active' }
const sessionOf = (user: typeof PERSON) => ({ user, activeDealership: NORD, memberships: [NORD], entitlements: ALL_ENTITLEMENTS })
const ANNA = sessionOf(PERSON)
const BEAT = sessionOf({ ...PERSON, id: 'user-beat', firstName: 'Beat', authIdentityId: 'auth-b' })
const UNAUTHORIZED = status(401, { error: { code: 'unauthorized', message: 'x', details: null } })

type Held = { resolve: (answer: unknown) => void; reject: (cause: Error) => void }
let held: Held[] = []
/** An answer the test gives, however late. */
const hold = () => new Promise<unknown>((resolve, reject) => held.push({ resolve, reject }))

/** Every request the opening page sent gets its answer now, and the page has time to act on it. */
const answerTheOpening = (answer: (request: Held) => void) =>
  act(async () => {
    held.splice(0).forEach(answer)
    await new Promise((resolve) => setTimeout(resolve, 30))
  })
const lateUnauthorized = (request: Held) => request.resolve(UNAUTHORIZED)
const noAnswer = (request: Held) => request.reject(new TypeError('Failed to fetch'))

function Probe() {
  const { user, logout } = useAuth()
  const [said, setSaid] = useState('')
  return (
    <>
      <output aria-label="user">{user?.firstName ?? 'nobody'}</output>
      <output aria-label="said">{said}</output>
      <button onClick={() => void api.get<{ said: string }>('/ping').then((answer) => setSaid(answer.said), () => undefined)}>ping</button>
      <button onClick={() => void logout().catch(() => undefined)}>sign out</button>
    </>
  )
}

function open(route: string, { more = [], strictMode }: { more?: FakeRoute[]; strictMode?: boolean } = {}) {
  const backend = installFakeBackend([
    ...more,
    { method: 'GET', match: /^\/auth\/me$/, handler: hold },
    { method: 'POST', match: /^\/auth\/login$/, handler: () => ({ mfaRequired: false, challengeId: null, factors: [], session: ANNA }) },
    { method: 'POST', match: /^\/auth\/mfa\/verify$/, handler: () => ({ mfaRequired: false, challengeId: null, factors: [], session: ANNA }) },
    { method: 'POST', match: /^\/auth\/invitations\/accept$/, handler: () => ({ mfaRequired: false, challengeId: null, factors: [], session: ANNA }) },
  ])
  renderWithProviders(
    <>
      <Probe />
      <Routes>
        <Route path="/login" element={<LoginPage />} />
        <Route path="/invitations/accept" element={<InvitationAcceptPage />} />
        <Route path="/" element={<ProtectedRoute><p>dashboard</p></ProtectedRoute>} />
      </Routes>
    </>,
    { route, strictMode },
  )
  return backend
}

const signedIn = (name: string) => waitFor(() => expect(screen.getByLabelText('user')).toHaveTextContent(name))

function signInWithPassword() {
  fireEvent.change(screen.getByLabelText(/E-Mail-Adresse/), { target: { value: 'anna@example.ch' } })
  fireEvent.change(screen.getByLabelText(/^Passwort/), { target: { value: 'a long enough password' } })
  fireEvent.click(screen.getByRole('button', { name: 'Anmelden' }))
}

const NEEDS_CODE: FakeRoute = {
  method: 'POST',
  match: /^\/auth\/login$/,
  handler: () => ({ mfaRequired: true, challengeId: 'c-1', factors: ['totp'], session: null }),
}

const WAYS_IN: [string, string, FakeRoute[], () => Promise<void>][] = [
  ['the password', '/login', [], async () => signInWithPassword()],
  ['the second factor', '/login', [NEEDS_CODE], async () => {
    signInWithPassword()
    fireEvent.change(await screen.findByLabelText(/Code/), { target: { value: '123456' } })
    fireEvent.click(screen.getByRole('button', { name: 'Bestätigen' }))
  }],
  ['an accepted invitation', '/invitations/accept?token=t', [], async () => {
    fireEvent.change(screen.getByLabelText(/Passwort/), { target: { value: 'a long enough password' } })
    fireEvent.submit(screen.getByLabelText(/Passwort/).closest('form')!)
  }],
]

// No request outlives its test: its answer would land in the next one.
afterEach(async () => {
  if (held.length > 0) await answerTheOpening(lateUnauthorized)
  held = []
})

describe('an answer to a request sent before the sign-in (KAN-1844)', () => {
  describe.each(WAYS_IN)('signed in with %s', (_way, route, more, signIn) => {
    it.each([
      ['a late 401', lateUnauthorized],
      ['a late failure without an answer', noAnswer],
    ])('%s of the opening «who am I» does not end the session', async (_what, late) => {
      open(route, { more })
      await signIn()
      await signedIn('Anna')

      await answerTheOpening(late)

      expect(screen.getByLabelText('user')).toHaveTextContent('Anna')
      expect(screen.getByText('dashboard')).toBeInTheDocument()
    })
  })

  it('nor does it when the page asked twice, as React does in development', async () => {
    open('/login', { strictMode: true })
    signInWithPassword()
    await signedIn('Anna')
    expect(held).toHaveLength(2)

    await answerTheOpening(lateUnauthorized)

    expect(screen.getByLabelText('user')).toHaveTextContent('Anna')
    expect(screen.getByText('dashboard')).toBeInTheDocument()
  })

  it('a late «you are Beat», of the cookie before, does not take the page from who signed in', async () => {
    open('/login')
    signInWithPassword()
    await signedIn('Anna')

    await answerTheOpening((request) => request.resolve(BEAT))

    expect(screen.getByLabelText('user')).toHaveTextContent('Anna')
  })

  it('the start page opens at once, not only when the opening question is answered', async () => {
    open('/login')
    signInWithPassword()
    expect(await screen.findByText('dashboard')).toBeInTheDocument()
    expect(held).toHaveLength(1)
  })

  it('a sign-out nobody answered does not end the next sign-in', async () => {
    const signOut: Held[] = []
    const more: FakeRoute[] = [
      { method: 'POST', match: /^\/auth\/logout$/, handler: () => new Promise((resolve, reject) => signOut.push({ resolve, reject })) },
      { method: 'GET', match: /^\/ping$/, handler: () => UNAUTHORIZED },
    ]
    open('/', { more })
    await answerTheOpening((request) => request.resolve(BEAT))
    await signedIn('Beat')

    fireEvent.click(screen.getByRole('button', { name: 'sign out' }))
    // Meanwhile another request finds the session gone, and somebody signs in.
    fireEvent.click(screen.getByRole('button', { name: 'ping' }))
    await screen.findByLabelText(/E-Mail-Adresse/)
    signInWithPassword()
    await signedIn('Anna')
    await act(async () => {
      signOut.forEach(noAnswer)
      await new Promise((resolve) => setTimeout(resolve, 30))
    })

    expect(signOut).toHaveLength(1)
    expect(screen.getByLabelText('user')).toHaveTextContent('Anna')
  })
})

describe('what stays as it was (KAN-237, KAN-1645)', () => {
  it('a 401 to a request sent after the sign-in ends the session', async () => {
    open('/login', { more: [{ method: 'GET', match: /^\/ping$/, handler: () => UNAUTHORIZED }] })
    signInWithPassword()
    await signedIn('Anna')
    await answerTheOpening(lateUnauthorized)

    fireEvent.click(screen.getByRole('button', { name: 'ping' }))

    await signedIn('nobody')
    expect(await screen.findByLabelText(/E-Mail-Adresse/)).toBeInTheDocument()
  })

  it('a signed-out visitor lands on the login form, and the page asks once', async () => {
    const backend = open('/')
    await answerTheOpening(lateUnauthorized)

    expect(await screen.findByLabelText(/E-Mail-Adresse/)).toBeInTheDocument()
    await act(() => new Promise<void>((resolve) => { setTimeout(resolve, 50) }))
    expect(backend.callsTo(/^\/auth\/me$/, 'GET')).toHaveLength(1)
  })

  // The cookie the page opened with is the session: what was asked meanwhile went out under it (the phone's
  // handover page uploads before it knows who is signed in).
  it('a request sent while the session was still being read keeps its answer', async () => {
    let answer = (_said: unknown) => {}
    open('/', { more: [{ method: 'GET', match: /^\/ping$/, handler: () => new Promise((resolve) => { answer = resolve }) }] })
    fireEvent.click(screen.getByRole('button', { name: 'ping' }))
    await answerTheOpening((request) => request.resolve(ANNA))
    await signedIn('Anna')

    await act(async () => answer({ said: 'pong' }))

    await waitFor(() => expect(screen.getByLabelText('said')).toHaveTextContent('pong'))
  })
})
