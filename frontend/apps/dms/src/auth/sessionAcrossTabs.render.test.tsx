// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { Route, Routes } from 'react-router-dom'
import { ALL_ENTITLEMENTS, ALL_GATED_CAPABILITIES, ALL_READABLE_MODULES, installFakeBackend, status, type FakeBackend } from '../test/fakeBackend'

// KAN-1811: the session is one cookie for every tab of the browser. After another person signs in, the Betrieb is
// switched or somebody signs out in one tab, the other tab showed the first person and Betrieb while its requests ran
// as the new session — a save there went out in the wrong name. Now it notices before it shows or sends anything more,
// and starts afresh with the session that is on. Two tabs of one browser: two app trees, each with its own instances
// of the app's modules (`vi.resetModules`: its own signed-in user, its own requests), as two tabs have; one cookie (the
// fake API), one BroadcastChannel between them.

const NOW = '2026-12-01T09:00:00Z'
const BETRIEBE = {
  nord: { id: 'nord', legalName: 'Garage Nord AG', status: 'active' },
  sued: { id: 'sued', legalName: 'Garage Süd AG', status: 'active' },
}
const PEOPLE = { anna: 'Anna', bruno: 'Bruno' }
type Person = keyof typeof PEOPLE
type Betrieb = keyof typeof BETRIEBE

/** The API behind one cookie: sign-in, switch and sign-out change it; every answer follows it. */
let meDelayMs = 0

function installBrowser(start: { person: Person; betrieb: Betrieb }) {
  let cookie: { person: Person; betrieb: Betrieb } | null = { ...start }
  const saves: { note: unknown; as: string }[] = []
  const layouts: { as: string }[] = []
  const me = () => {
    const { person, betrieb } = cookie!
    return {
      user: {
        id: person, dealershipId: 'nord', firstName: PEOPLE[person], lastName: 'Muster', email: `${person}@example.ch`, phone: null,
        role: 'service_advisor', accessRoles: ['sales'], isDealerManager: false, employmentStatus: 'active', authIdentityId: `auth-${person}`,
        status: 'active', version: 1, createdAt: NOW, updatedAt: NOW,
      },
      activeDealership: BETRIEBE[betrieb],
      memberships: [BETRIEBE.nord, BETRIEBE.sued],
      entitlements: ALL_ENTITLEMENTS,
      writableCapabilities: ALL_GATED_CAPABILITIES,
      readableModules: ALL_READABLE_MODULES,
      isActiveDealershipManager: false,
    }
  }
  const backend = installFakeBackend([
    {
      method: 'GET', match: /^\/auth\/me$/,
      handler: () => {
        // The answer is the cookie as it is when asked; a slow line delivers it later.
        const answer = cookie ? me() : status(401, { error: { code: 'unauthorized' } })
        return meDelayMs ? new Promise((resolve) => setTimeout(() => resolve(answer), meDelayMs)) : answer
      },
    },
    { method: 'GET', match: /^\/me\/preferences\/grid:desk$/, handler: () => ({ payload: {} }) },
    {
      method: 'PUT', match: /^\/me\/preferences\/grid:desk$/,
      handler: () => {
        layouts.push({ as: cookie ? cookie.person : 'nobody' })
        return { payload: {} }
      },
    },
    {
      method: 'POST', match: /^\/auth\/login$/,
      handler: (req) => {
        cookie = { person: String((req.body as { email: string }).email).split('@')[0] as Person, betrieb: 'nord' }
        return { session: me() }
      },
    },
    {
      method: 'POST', match: /^\/auth\/switch-dealership$/,
      handler: (req) => {
        cookie = { ...cookie!, betrieb: (req.body as { dealershipId: Betrieb }).dealershipId }
        return me()
      },
    },
    { method: 'POST', match: /^\/auth\/logout$/, handler: () => { cookie = null; return status(204) } },
    {
      method: 'POST', match: /^\/notes$/,
      handler: (req) => {
        if (!cookie) return status(401, { error: { code: 'unauthorized' } })
        saves.push({ note: (req.body as { note: string }).note, as: `${cookie.person}/${cookie.betrieb}` })
        return { ok: true }
      },
    },
  ])
  return { backend: backend as FakeBackend, saves, layouts, cookie: () => cookie }
}

/** One tab: the app's modules loaded afresh, a screen of the desk under them — who it shows, a field typed into, its
 * save, a column width kept as a preference — and the three ways to change the session. */
async function openTab() {
  vi.resetModules()
  await import('../test/texts') // this tab's own i18n, loaded as the test setup loads the first one
  const { api } = await import('../api/client')
  const { ProtectedRoute } = await import('../shared/routes/ProtectedRoute')
  const { PerSession } = await import('../shared/sessionDuties')
  const { usePersistedPreference } = await import('../shared/usePersistedPreference')
  const { renderWithProviders } = await import('../test/renderWithProviders')
  const { useAuth } = await import('./AuthContext')

  function Desk() {
    const { user, activeDealership, login, logout, switchDealership } = useAuth()
    const [note, setNote] = useState('')
    const layout = usePersistedPreference('grid:desk', 'dms.desk', { schemaVersion: 1, width: 100 })
    return (
      <div>
        <p data-testid="shown">{`${user?.firstName}/${activeDealership?.legalName}`}</p>
        <input aria-label="Notiz" value={note} onChange={(e) => setNote(e.target.value)} />
        <button type="button" onClick={() => void api.post('/notes', { note })}>Speichern</button>
        <button type="button" onClick={() => layout.update({ width: layout.value.width + 10 })}>Spalte breiter</button>
        <button type="button" onClick={() => void login('bruno@example.ch', 'pw')}>Bruno meldet sich an</button>
        <button type="button" onClick={() => void switchDealership('sued')}>Zu Süd wechseln</button>
        <button type="button" onClick={() => void switchDealership('nord')}>Zu Nord wechseln</button>
        <button type="button" onClick={() => void logout()}>Abmelden</button>
      </div>
    )
  }

  const { container } = renderWithProviders(
    <Routes>
      {/* As both shells mount a page: anew for each person and Betrieb (ADR-509). */}
      <Route path="/" element={<ProtectedRoute><PerSession><Desk /></PerSession></ProtectedRoute>} />
      <Route path="/login" element={<p data-testid="login-page">Anmelden</p>} />
    </Routes>,
    { route: '/' },
  )
  return within(container as HTMLElement)
}

async function twoTabs() {
  const browser = installBrowser({ person: 'anna', betrieb: 'nord' })
  const first = await openTab()
  const second = await openTab()
  for (const tab of [first, second]) await waitFor(() => expect(tab.getByTestId('shown')).toHaveTextContent('Anna/Garage Nord AG'))
  // The other tab has an entry typed, not saved.
  await userEvent.type(second.getByRole('textbox', { name: 'Notiz' }), 'für Anna')
  return { ...browser, first, second }
}

afterEach(() => {
  meDelayMs = 0
  cleanup()
})

describe('two tabs of one browser (KAN-1811)', () => {
  it('another person signing in in one tab: the other shows them, starts afresh, and saves as them', async () => {
    const { first, second, saves } = await twoTabs()

    await userEvent.click(first.getByRole('button', { name: 'Bruno meldet sich an' }))

    await waitFor(() => expect(second.getByTestId('shown')).toHaveTextContent('Bruno/Garage Nord AG'))
    // The page was mounted afresh: Anna's entry is not offered to Bruno to save.
    expect(second.getByRole('textbox', { name: 'Notiz' })).toHaveValue('')
    await userEvent.type(second.getByRole('textbox', { name: 'Notiz' }), 'von Bruno')
    await userEvent.click(second.getByRole('button', { name: 'Speichern' }))
    await waitFor(() => expect(saves).toEqual([{ note: 'von Bruno', as: 'bruno/nord' }]))
  })

  it('a switch of the Betrieb in one tab: the other shows the Betrieb the session is in', async () => {
    const { first, second, saves } = await twoTabs()

    await userEvent.click(first.getByRole('button', { name: 'Zu Süd wechseln' }))

    await waitFor(() => expect(second.getByTestId('shown')).toHaveTextContent('Anna/Garage Süd AG'))
    expect(second.getByRole('textbox', { name: 'Notiz' })).toHaveValue('')
    await userEvent.click(second.getByRole('button', { name: 'Speichern' }))
    await waitFor(() => expect(saves).toEqual([{ note: '', as: 'anna/sued' }]))
  })

  it('a sign-out in one tab: the other is signed out, with nothing left to save', async () => {
    const { first, second, backend } = await twoTabs()

    await userEvent.click(first.getByRole('button', { name: 'Abmelden' }))

    await waitFor(() => expect(second.getByTestId('login-page')).toBeTruthy())
    expect(second.queryByRole('button', { name: 'Speichern' })).toBeNull()
    expect(backend.callsTo(/^\/notes$/)).toEqual([])
  })

  it('a tab does not act on its own change, and one session read again changes nothing', async () => {
    const { first, second, backend } = await twoTabs()
    const reads = () => backend.callsTo(/^\/auth\/me$/).length
    const before = reads()

    await userEvent.click(first.getByRole('button', { name: 'Zu Süd wechseln' }))
    await waitFor(() => expect(second.getByTestId('shown')).toHaveTextContent('Anna/Garage Süd AG'))

    // The other tab read the session once; the tab that switched read nothing more.
    expect(reads() - before).toBe(1)
    expect(first.getByTestId('shown')).toHaveTextContent('Anna/Garage Süd AG')
  })

  it('a column width of the first person still waiting to be saved is not saved in the next one\'s name', async () => {
    const { first, second, layouts } = await twoTabs()
    meDelayMs = 50
    await userEvent.click(second.getByRole('button', { name: 'Spalte breiter' })) // on its debounce

    await userEvent.click(first.getByRole('button', { name: 'Bruno meldet sich an' }))

    await waitFor(() => expect(second.getByTestId('shown')).toHaveTextContent('Bruno/Garage Nord AG'))
    await new Promise((resolve) => setTimeout(resolve, 800)) // past the debounce
    expect(layouts.filter(({ as }) => as !== 'anna')).toEqual([])
  })

  it('two changes while the other tab still reads the first: it shows the session that is on', async () => {
    const { first, second, cookie } = await twoTabs()
    meDelayMs = 300

    await userEvent.click(first.getByRole('button', { name: 'Zu Süd wechseln' }))
    await waitFor(() => expect(first.getByTestId('shown')).toHaveTextContent('Anna/Garage Süd AG'))
    await userEvent.click(first.getByRole('button', { name: 'Zu Nord wechseln' }))
    await waitFor(() => expect(first.getByTestId('shown')).toHaveTextContent('Anna/Garage Nord AG'))

    expect(cookie()).toEqual({ person: 'anna', betrieb: 'nord' })
    await new Promise((resolve) => setTimeout(resolve, 900)) // both reads answered
    expect(second.getByTestId('shown')).toHaveTextContent('Anna/Garage Nord AG')
  })
})
