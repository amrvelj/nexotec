// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { act, fireEvent, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useMutation, useQuery, useQueryClient, type QueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { api } from '../api/client'
import { createQueryClient } from '../api/queryClient'
import { InvitationAcceptPage } from '../modules/account/pages/InvitationAcceptPage'
import { useAuth } from './AuthContext'
import { renderWithProviders } from '../test/renderWithProviders'
import { ALL_ENTITLEMENTS, installFakeBackend, status, type FakeRoute } from '../test/fakeBackend'

// KAN-1613 — the browser kept the answers it had loaded across a change of
// session: after a switch of the Betrieb the open list still showed the
// previous Betrieb's rows (and showed them first when opened again), and
// after a sign-out the next user first saw the previous user's rows. The
// stored answers are dropped where the session changes (AuthContext), not
// by naming the Betrieb in every query key — so these probes deliberately
// use keys that do not name it, as the lists in question do.

const USER_A = {
  id: 'user-a', dealershipId: 'd-1', firstName: 'Anna', lastName: 'Nord', email: 'anna@example.ch',
  phone: null, role: 'service_advisor', accessRoles: ['sales'], isDealerManager: false, employmentStatus: 'active',
  authIdentityId: 'auth-a', status: 'active', version: 1,
  createdAt: '2026-01-01T00:00:00Z', updatedAt: '2026-01-01T00:00:00Z', createdBy: null, updatedBy: null,
  hasPhoto: false,
}
const USER_B = { ...USER_A, id: 'user-b', firstName: 'Beat', lastName: 'Süd', email: 'beat@example.ch', authIdentityId: 'auth-b' }
const NORD = { id: 'd-1', legalName: 'Garage Nord AG' }
const SUED = { id: 'd-2', legalName: 'Garage Süd AG' }

type Server = { betrieb: typeof NORD; user: typeof USER_A | null; hold: Promise<void> | null }

function session(server: Server) {
  return { user: server.user, activeDealership: server.betrieb, memberships: [NORD, SUED], entitlements: ALL_ENTITLEMENTS }
}

/** The server answers for whoever the session is now — as the real one does. */
function install(server: Server, more: FakeRoute[] = []) {
  // The answer is the one for the session at the moment the request arrived, however late it is sent back.
  const answer = async <T,>(value: (at: Server) => T): Promise<T | ReturnType<typeof status>> => {
    const at = { ...server }
    if (server.hold) await server.hold
    if (!at.user) return status(401, { error: { code: 'unauthorized', message: 'x', details: null } })
    return value(at)
  }
  return installFakeBackend([
    ...more,
    { method: 'GET', match: /\/me\/preferences\/ui$/, handler: () => ({ payload: { schemaVersion: 1, sidebarCollapsed: false, uiLanguage: 'de', density: 'default' } }) },
    {
      method: 'GET',
      match: /\/auth\/me$/,
      handler: () => (server.user ? session(server) : status(401, { error: { code: 'unauthorized', message: 'x', details: null } })),
    },
    {
      method: 'POST',
      match: /\/auth\/switch-dealership$/,
      handler: (req) => {
        const wanted = (req.body as { dealershipId: string }).dealershipId
        if (wanted === 'refused') return status(403, { error: { code: 'forbidden', message: 'x', details: null } })
        server.betrieb = wanted === SUED.id ? SUED : NORD
        return session(server)
      },
    },
    { method: 'POST', match: /\/auth\/logout$/, handler: () => { server.user = null; return null } },
    {
      method: 'POST',
      match: /\/auth\/login$/,
      handler: () => { server.user = USER_B; server.betrieb = SUED; return { session: session(server) } },
    },
    {
      method: 'GET',
      match: /^\/valuations$/,
      handler: () => answer((at) => ({ items: [{ id: `row-${at.user?.id}-${at.betrieb.id}`, label: `${at.betrieb.legalName} · ${at.user?.firstName}` }] })),
    },
    {
      method: 'GET',
      match: /^\/valuations\/v1$/,
      handler: () => answer((at) => ({ id: 'v1', label: `Bewertung ${at.betrieb.legalName}` })),
    },
  ])
}

function holdTheServer(server: Server): () => void {
  let release = () => {}
  server.hold = new Promise<void>((resolve) => { release = resolve })
  return () => { server.hold = null; release() }
}

function List({ longFreshness = false }: { longFreshness?: boolean }) {
  const list = useQuery({
    queryKey: ['valuations', 'list'],
    queryFn: () => api.get<{ items: Array<{ id: string; label: string }> }>('/valuations'),
    ...(longFreshness ? { staleTime: Infinity } : {}),
  })
  return <ul aria-label="list">{list.data?.items.map((row) => <li key={row.id}>{row.label}</li>)}</ul>
}

function Record() {
  const record = useQuery({ queryKey: ['valuations', 'v1'], queryFn: () => api.get<{ id: string; label: string }>('/valuations/v1') })
  return <p aria-label="record">{record.data?.label ?? ''}</p>
}

function Screen({ longFreshness = false }: { longFreshness?: boolean }) {
  const { user, switchDealership, logout, login } = useAuth()
  const [listOpen, setListOpen] = useState(true)
  const [message, setMessage] = useState('')
  if (!user) return <button onClick={() => void login('beat@example.ch', 'pw')}>sign in</button>
  return (
    <>
      <button onClick={() => switchDealership(SUED.id).catch(() => setMessage('refused'))}>to Süd</button>
      <button onClick={() => switchDealership('refused').catch(() => setMessage('refused'))}>refused switch</button>
      <button onClick={() => setListOpen((open) => !open)}>toggle list</button>
      <button onClick={() => void logout()}>sign out</button>
      <output aria-label="message">{message}</output>
      {listOpen && <List longFreshness={longFreshness} />}
      {listOpen && <Record />}
    </>
  )
}

function render(server: Server, longFreshness = false) {
  install(server)
  // The app's own client (main.tsx): its cache keeps an unmounted list's answer, as a user's tab does.
  return renderWithProviders(<Screen longFreshness={longFreshness} />, { queryClient: createQueryClient() })
}

const NORD_ROW = 'Garage Nord AG · Anna'
const SUED_ROW = 'Garage Süd AG · Anna'

describe('the stored answers belong to the session that loaded them (KAN-1613)', () => {
  it.each([false, true])(
    'a switch of the Betrieb never shows the first Betrieb’s list or record again, also while the server is slow (long freshness: %s)',
    async (longFreshness) => {
      const user = userEvent.setup()
      const server: Server = { betrieb: NORD, user: USER_A, hold: null }
      render(server, longFreshness)
      expect(await screen.findByText(NORD_ROW)).toBeInTheDocument()
      expect(await screen.findByText('Bewertung Garage Nord AG')).toBeInTheDocument()

      const release = holdTheServer(server)
      await user.click(screen.getByRole('button', { name: 'to Süd' }))
      await waitFor(() => expect(screen.queryByText(NORD_ROW)).toBeNull())
      expect(screen.queryByText('Bewertung Garage Nord AG')).toBeNull()

      act(release)
      expect(await screen.findByText(SUED_ROW)).toBeInTheDocument()
      expect(await screen.findByText('Bewertung Garage Süd AG')).toBeInTheDocument()
      expect(screen.queryByText(NORD_ROW)).toBeNull()
    },
  )

  it('an answer for the first Betrieb still in flight at the switch never reaches the screen', async () => {
    const user = userEvent.setup()
    const server: Server = { betrieb: NORD, user: USER_A, hold: null }
    install(server)
    const queryClient = createQueryClient()
    renderWithProviders(<Screen />, { queryClient })
    expect(await screen.findByText(NORD_ROW)).toBeInTheDocument()

    // The list asks again under Nord, and the server is slow to answer it.
    const release = holdTheServer(server)
    void queryClient.refetchQueries({ queryKey: ['valuations', 'list'] })
    await user.click(screen.getByRole('button', { name: 'to Süd' }))
    await waitFor(() => expect(screen.queryByText(NORD_ROW)).toBeNull())

    act(release)
    expect(await screen.findByText(SUED_ROW)).toBeInTheDocument()
    await new Promise((resolve) => setTimeout(resolve, 20))
    expect(screen.queryByText(NORD_ROW)).toBeNull()
  })

  it('a list opened again after the switch never shows the first Betrieb’s rows first', async () => {
    const user = userEvent.setup()
    const server: Server = { betrieb: NORD, user: USER_A, hold: null }
    render(server)
    expect(await screen.findByText(NORD_ROW)).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'toggle list' }))
    expect(screen.queryByText(NORD_ROW)).toBeNull()

    await user.click(screen.getByRole('button', { name: 'to Süd' }))
    const release = holdTheServer(server)
    await user.click(screen.getByRole('button', { name: 'toggle list' }))
    await new Promise((resolve) => setTimeout(resolve, 20))
    expect(screen.queryByText(NORD_ROW)).toBeNull()

    act(release)
    expect(await screen.findByText(SUED_ROW)).toBeInTheDocument()
  })

  it('after a sign-out the next user in the same tab never sees a row of the previous one', async () => {
    const user = userEvent.setup()
    const server: Server = { betrieb: NORD, user: USER_A, hold: null }
    render(server)
    expect(await screen.findByText(NORD_ROW)).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'sign out' }))
    const release = holdTheServer(server)
    await user.click(await screen.findByRole('button', { name: 'sign in' }))
    await screen.findByLabelText('list')
    await new Promise((resolve) => setTimeout(resolve, 20))
    expect(screen.queryByText(NORD_ROW)).toBeNull()

    act(release)
    expect(await screen.findByText('Garage Süd AG · Beat')).toBeInTheDocument()
    expect(screen.queryByText(NORD_ROW)).toBeNull()
  })

  it('after a session that ended with a 401 the next user never sees a row of the previous one', async () => {
    const user = userEvent.setup()
    const server: Server = { betrieb: NORD, user: USER_A, hold: null }
    render(server)
    expect(await screen.findByText(NORD_ROW)).toBeInTheDocument()

    // The session ends on the server; the next request — any screen's — is refused with 401.
    server.user = null
    await act(async () => {
      await api.get('/valuations').catch(() => undefined)
    })
    const signIn = await screen.findByRole('button', { name: 'sign in' })

    const release = holdTheServer(server)
    await user.click(signIn)
    await screen.findByLabelText('list')
    await new Promise((resolve) => setTimeout(resolve, 20))
    expect(screen.queryByText(NORD_ROW)).toBeNull()

    act(release)
    expect(await screen.findByText('Garage Süd AG · Beat')).toBeInTheDocument()
  })

  it.each(['to Süd', 'sign out'])('a change refused to the last holder is gone too, one that is still answered with it (KAN-1702): %s', async (button) => {
    const user = userEvent.setup()
    install({ betrieb: NORD, user: USER_A, hold: null })
    const queryClient = createQueryClient()
    renderWithProviders(<Screen />, { queryClient })
    expect(await screen.findByText(NORD_ROW)).toBeInTheDocument()
    let refuse = () => {}
    const kept = queryClient.getMutationCache()
    const send = (mutationFn: () => Promise<never>) =>
      kept.build(queryClient, { mutationFn, gcTime: Infinity }).execute(undefined).catch(() => undefined)
    await send(() => Promise.reject(new Error('refused')))
    const late = send(() => new Promise<never>((_resolve, reject) => (refuse = () => reject(new Error('late')))))
    expect(kept.getAll()).toHaveLength(2)

    await user.click(screen.getByRole('button', { name: button }))
    await waitFor(() => expect(screen.queryByText(NORD_ROW)).toBeNull())
    refuse()
    await late
    expect(kept.getAll()).toHaveLength(0)
  })

  it('a refused switch (403) changes nothing on screen', async () => {
    const user = userEvent.setup()
    const server: Server = { betrieb: NORD, user: USER_A, hold: null }
    const backend = install(server)
    renderWithProviders(<Screen />, { queryClient: createQueryClient() })
    expect(await screen.findByText(NORD_ROW)).toBeInTheDocument()
    const listCalls = backend.callsTo(/^\/valuations$/, 'GET').length

    await user.click(screen.getByRole('button', { name: 'refused switch' }))
    expect(await screen.findByText('refused')).toBeInTheDocument()

    expect(screen.getByText(NORD_ROW)).toBeInTheDocument()
    expect(screen.getByText('Bewertung Garage Nord AG')).toBeInTheDocument()
    expect(backend.callsTo(/^\/valuations$/, 'GET')).toHaveLength(listCalls)
  })
})

// KAN-1645 — a save still on its way when the session changes: its answer comes back to the page of the session
// before, which wrote it into the cache of the one after. Whatever the page does with the answer, it gets none.

/** The record's page: three ways the app saves, each writing the answer (or what was there before) into the cache. */
function Saves() {
  const queryClient = useQueryClient()
  const { user, switchDealership, logout, login } = useAuth()
  const record = useQuery({
    queryKey: ['valuations', 'v1'],
    queryFn: () => api.get<{ id: string; label: string }>('/valuations/v1'),
    enabled: user !== null,
  })
  const keep = (data: unknown) => queryClient.setQueryData(['valuations', 'v1', 'saved'], data)
  const save = useMutation({ mutationFn: () => api.patch('/valuations/v1', { how: 'saved' }), onSuccess: keep })
  const refused = useMutation({
    mutationFn: () => api.patch('/valuations/v1', { how: 'refused' }),
    onMutate: () => record.data,
    onError: (_error, _variables, before) => keep(before),
  })
  const direct = async () => keep(await api.patch('/valuations/v1', { how: 'saved' }))
  const upload = async () => keep(await api.putBinary('/valuations/v1/photo', new Blob(['x']), 'image/png'))
  return (
    <>
      <output aria-label="user">{user?.firstName ?? 'nobody'}</output>
      <p aria-label="record">{record.data?.label ?? ''}</p>
      <button onClick={() => save.mutate()}>a mutation that is saved</button>
      <button onClick={() => refused.mutate()}>a mutation that is refused</button>
      <button onClick={() => void direct()}>a save without a mutation</button>
      <button onClick={() => void upload()}>an upload</button>
      <button onClick={() => void switchDealership(SUED.id)}>a switch</button>
      <button onClick={() => void logout()}>a sign-out</button>
      <button onClick={() => void login('beat@example.ch', 'pw')}>a sign-in over it</button>
    </>
  )
}

/** Everything the cache holds, as text: Anna works at Nord, and the server names both in every answer. */
const held = (queryClient: QueryClient) => JSON.stringify(queryClient.getQueryCache().getAll().map((query) => query.state.data ?? null))

function installSaves(server: Server) {
  let answer = () => {}
  const waits = new Promise<void>((resolve) => { answer = resolve })
  let refuse = status(409, { error: { code: 'conflict', message: 'x', details: null } })
  const backend = install(server, [
    {
      method: 'PATCH',
      match: /^\/valuations\/v1$/,
      handler: async ({ body }) => {
        const label = `gespeichert ${server.betrieb.legalName} · ${server.user?.firstName}`
        await waits
        return (body as { how: string }).how === 'refused' ? refuse : { id: 'v1', label }
      },
    },
    {
      method: 'PUT',
      match: /^\/valuations\/v1\/photo$/,
      handler: async () => {
        const label = `Foto ${server.betrieb.legalName}`
        await waits
        return { id: 'v1', label }
      },
    },
    {
      method: 'POST',
      match: /^\/auth\/invitations\/accept$/,
      handler: () => { server.user = USER_B; server.betrieb = SUED; return { session: session(server) } },
    },
  ])
  return { backend, answer, refuseWith: (next: ReturnType<typeof status>) => { refuse = next } }
}

async function openSaves(over?: { route: string }) {
  const server: Server = { betrieb: NORD, user: USER_A, hold: null }
  const saves = installSaves(server)
  const queryClient = createQueryClient()
  renderWithProviders(over ? <><Saves /><InvitationAcceptPage /></> : <Saves />, { queryClient, route: over?.route })
  expect(await screen.findByText('Bewertung Garage Nord AG')).toBeInTheDocument()
  return { ...saves, queryClient }
}

const press = (name: string) => fireEvent.click(screen.getByRole('button', { name }))
const settle = () => act(() => new Promise<void>((resolve) => { setTimeout(resolve, 30) }))

describe('a save that answers after the session has changed (KAN-1645)', () => {
  const CHANGES = [
    ['a switch', 'Bewertung Garage Süd AG', 'Anna'],
    ['a sign-out', '', 'nobody'],
    ['a sign-in over it', 'Bewertung Garage Süd AG', 'Beat'],
  ] as const
  const SAVES = ['a mutation that is saved', 'a mutation that is refused', 'a save without a mutation', 'an upload']

  it.each(CHANGES.flatMap((change) => SAVES.map((how) => [how, ...change] as const)))(
    '%s, then %s: nothing of the old session is in the cache',
    async (how, change, record, user) => {
      const { queryClient, backend, answer } = await openSaves()

      press(how)
      await waitFor(() => expect(backend.calls.at(-1)?.pathname).toMatch(/^\/valuations\/v1/))
      press(change)
      await waitFor(() => expect(screen.getByLabelText('user')).toHaveTextContent(user))
      await waitFor(() => expect(screen.getByLabelText('record').textContent).toBe(record))
      answer()
      await settle()

      expect(held(queryClient)).not.toMatch(/Nord|Foto|gespeichert/)
      expect(screen.getByLabelText('record').textContent).toBe(record)
      // Nor does it hold up a save of the next session that waits for its kind (`useIsMutating`).
      expect(queryClient.isMutating()).toBe(0)
    },
  )

  it('a save answered in the same session is kept as before', async () => {
    const { queryClient, answer } = await openSaves()
    press('a save without a mutation')
    answer()
    await waitFor(() => expect(held(queryClient)).toContain('gespeichert Garage Nord AG · Anna'))
  })

  it('an old request refused with 401 does not end the next session', async () => {
    const { answer, refuseWith } = await openSaves()
    refuseWith(status(401, { error: { code: 'unauthorized', message: 'x', details: null } }))
    press('a mutation that is refused')
    press('a sign-in over it')
    await waitFor(() => expect(screen.getByLabelText('user')).toHaveTextContent('Beat'))
    answer()
    await settle()
    expect(screen.getByLabelText('user')).toHaveTextContent('Beat')
  })
})

describe('a session taken over by another person starts with an empty cache (KAN-1645)', () => {
  it.each([
    ['a sign-in', undefined, () => press('a sign-in over it')],
    [
      'an accepted invitation',
      { route: '/invitations/accept?token=t' },
      () => {
        fireEvent.change(screen.getByLabelText(/Passwort/), { target: { value: 'a long enough password' } })
        fireEvent.submit(screen.getByLabelText(/Passwort/).closest('form')!)
      },
    ],
  ] as const)('%s while another session is live', async (_what, over, takeOver) => {
    const { queryClient } = await openSaves(over)
    // An answer no screen shows at the moment, too.
    queryClient.setQueryData(['valuations', 'list'], { items: ['Garage Nord AG'] })
    const seen: string[] = []
    const stop = queryClient.getQueryCache().subscribe(() => {
      if (screen.getByLabelText('user').textContent === 'Beat') seen.push(held(queryClient))
    })

    takeOver()
    await waitFor(() => expect(screen.getByLabelText('user')).toHaveTextContent('Beat'))
    expect(await screen.findByText('Bewertung Garage Süd AG')).toBeInTheDocument()
    stop()

    expect(held(queryClient)).not.toContain('Nord')
    expect(seen.filter((cache) => cache.includes('Nord'))).toEqual([])
  })
})
