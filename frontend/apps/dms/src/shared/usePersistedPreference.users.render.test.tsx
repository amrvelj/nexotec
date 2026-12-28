// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useLayoutEffect } from 'react'
import i18n, { storedUiLanguage } from '../i18n'
import { createQueryClient } from '../api/queryClient'
import { useAuth } from '../auth/AuthContext'
import { useStockKeyFiguresFold } from '../modules/stock/components/useStockKeyFiguresFold'
import { useOpenPointsFold } from '../modules/stock/components/stock-detail/useOpenPointsFold'
import { installFakeBackend, status } from '../test/fakeBackend'
import { renderWithProviders } from '../test/renderWithProviders'
import { PerSession, useApplyUiLanguage } from './sessionDuties'
import { useGridPreferences } from './grid/useGridPreferences'
import { useSavedViews } from './grid/useSavedViews'
import { useUiPreferencesContext } from './UiPreferencesContext'

// KAN-1655: on a shared desk the browser kept the layouts, saved views and folded cards of the person who signed out,
// under names that said nothing of whose they were. The next person was shown them where the server had nothing of
// theirs, and the first change they made stored the lot under their own name. The copies are each user's own now: every
// consumer of `usePersistedPreference` is mounted here, and the server answers for whoever is signed in.

const SCOPES = ['grid:contacts', 'views:contacts', 'list:stock.keyFigures', 'detail:stock.openPoints', 'ui']
type Payloads = Record<string, Record<string, unknown>>

const ANNA: Payloads = {
  'grid:contacts': { schemaVersion: 1, columnLayout: null, sort: [{ field: 'anna', direction: 'desc' }] },
  'views:contacts': { schemaVersion: 1, views: [{ id: 'v-1', name: 'Annas Ansicht', snapshot: { columnLayout: null, sort: [], filters: [] } }] },
  'list:stock.keyFigures': { schemaVersion: 1, shown: false },
  'detail:stock.openPoints': { schemaVersion: 1, open: false },
  ui: { schemaVersion: 1, sidebarCollapsed: true, uiLanguage: 'fr', density: 'compact' },
}

function install(beat: Payloads) {
  const stored: Record<string, Payloads> = { anna: structuredClone(ANNA), beat }
  const server = { user: 'anna' as string | null, hold: null as Promise<void> | null }
  const session = () => ({
    user: { id: server.user, dealershipId: 'd-1', firstName: server.user, lastName: 'X', email: 'x@example.ch', status: 'active', version: 1 },
    activeDealership: { id: 'd-1', legalName: 'Garage Nord AG' },
    memberships: [{ id: 'd-1', legalName: 'Garage Nord AG' }],
  })
  const refused = () => status(401, { error: { code: 'unauthorized', message: 'x', details: null } })
  const backend = installFakeBackend([
    { method: 'GET', match: /^\/auth\/me$/, handler: () => (server.user ? session() : refused()) },
    { method: 'POST', match: /^\/auth\/logout$/, handler: () => { server.user = null; return null } },
    {
      method: 'POST',
      match: /^\/auth\/login$/,
      handler: ({ body }) => { server.user = (body as { email: string }).email; return { session: session() } },
    },
    {
      method: 'GET',
      match: /^\/me\/preferences\/./,
      handler: async ({ pathname }) => {
        const { user } = server
        if (server.hold) await server.hold
        if (!user) return refused()
        return { payload: stored[user][pathname.split('/').pop()!] ?? {} }
      },
    },
    { method: 'PUT', match: /^\/me\/preferences\/./, handler: ({ body }) => (server.user ? { payload: body } : refused()) },
  ])
  return {
    server,
    /** What was stored for whoever was signed in since call `from`. */
    puts: (from = 0) => backend.calls.slice(from).filter((call) => call.method === 'PUT'),
    callCount: () => backend.calls.length,
  }
}

/** Every reading drawn while a user was signed in: what the browser may paint, which `waitFor` never sees. */
let drawn: { user: string; shown: string }[] = []

function Desk() {
  const { user, logout } = useAuth()
  const ui = useUiPreferencesContext()
  useApplyUiLanguage(ui.uiLanguage)
  const grid = useGridPreferences('contacts', { sort: [{ field: 'default', direction: 'asc' }] })
  const views = useSavedViews('contacts')
  const figures = useStockKeyFiguresFold()
  const points = useOpenPointsFold()
  const shown = [
    `sort ${grid.sort[0].field}`,
    `views ${views.views.map((view) => view.name).join()}`,
    `figures ${figures.shown}`,
    `points ${points.open}`,
    `sidebar ${ui.sidebarCollapsed ? 'narrow' : 'wide'}`,
    `density ${ui.density}`,
  ].join(' · ')
  useLayoutEffect(() => {
    drawn.push({ user: user!.id, shown })
  })
  return (
    <>
      <output aria-label="desk">{shown}</output>
      <button onClick={() => grid.setSort([{ field: 'chosen', direction: 'asc' }])}>sort</button>
      <button onClick={() => views.saveView('Neu', { columnLayout: null, sort: [], filters: [] } as never)}>save a view</button>
      <button onClick={() => figures.setShown(false)}>fold the figures</button>
      <button onClick={points.toggle}>fold the points</button>
      <button onClick={() => ui.setSidebarCollapsed(true)}>narrow the sidebar</button>
      <button onClick={() => void logout()}>sign out</button>
    </>
  )
}

function Door({ asInTheShell = false }: { asInTheShell?: boolean }) {
  const { user, login } = useAuth()
  return (
    <>
      <output aria-label="user">{user?.id ?? 'nobody'}</output>
      <button onClick={() => void login('anna', 'x')}>Anna</button>
      <button onClick={() => void login('beat', 'x')}>Beat</button>
      {user && (asInTheShell ? <PerSession><Desk /></PerSession> : <Desk />)}
    </>
  )
}

const DEFAULTS = 'sort default · views · figures true · points true · sidebar wide · density default'
const ANNAS = 'sort anna · views Annas Ansicht · figures false · points false · sidebar narrow · density compact'
const desk = () => screen.getByLabelText('desk').textContent?.replace(/\s+/g, ' ')
const user = userEvent.setup()
const press = (name: string) => user.click(screen.getByRole('button', { name }))
const signedIn = (id: string) => waitFor(() => expect(screen.getByLabelText('user')).toHaveTextContent(id))
const drawnFor = (id: string) => drawn.filter((each) => each.user === id).map((each) => each.shown.replace(/\s+/g, ' '))
const settle = (ms = 30) => new Promise((resolve) => setTimeout(resolve, ms))

/** Anna worked here, and her copies are in this browser; then she signed out. */
async function annaWorkedHere(beat: Payloads) {
  const api = install(beat)
  renderWithProviders(<Door />, { queryClient: createQueryClient() })
  await signedIn('anna')
  await waitFor(() => expect(desk()).toBe(ANNAS))
  await press('sign out')
  await signedIn('nobody')
  return api
}

beforeEach(() => { drawn = [] })
afterEach(async () => {
  window.localStorage.clear()
  await i18n.changeLanguage('de')
})

describe('the next person at the same browser (KAN-1655)', () => {
  it.each<[string, Payloads, string]>([
    ['nothing', {}, DEFAULTS],
    [
      'only a part',
      { 'grid:contacts': { columnLayout: null }, 'views:contacts': { schemaVersion: 1 }, ui: { density: 'comfortable' } },
      DEFAULTS.replace('density default', 'density comfortable'),
    ],
  ])('is shown nothing of the first one where the server holds %s of theirs', async (_, beat, expected) => {
    const api = await annaWorkedHere(beat)

    await press('Beat')
    await signedIn('beat')
    await settle()

    expect(desk()).toBe(expected)
    expect(new Set(drawnFor('beat'))).toEqual(new Set([DEFAULTS, expected]))
    expect(api.puts()).toEqual([])
  })

  it.each<[string, Payloads]>([
    ['nothing', {}],
    ['only a part', { 'grid:contacts': { columnLayout: null }, 'views:contacts': { schemaVersion: 1 }, ui: { density: 'default' } }],
  ])('stores nothing of the first one with a change of their own where the server holds %s', async (_, beat) => {
    const api = await annaWorkedHere(beat)
    await press('Beat')
    await signedIn('beat')
    await settle()
    const before = api.callCount()

    for (const name of ['sort', 'save a view', 'fold the figures', 'fold the points', 'narrow the sidebar']) await press(name)
    await waitFor(() => expect(api.puts(before)).toHaveLength(SCOPES.length), { timeout: 3000 })

    const bodies = Object.fromEntries(api.puts(before).map((call) => [call.pathname.split('/').pop(), call.body]))
    expect(bodies['grid:contacts']).toEqual({ schemaVersion: 1, columnLayout: null, sort: [{ field: 'chosen', direction: 'asc' }] })
    expect(bodies['views:contacts']).toEqual({ schemaVersion: 1, views: [expect.objectContaining({ name: 'Neu' })] })
    expect(bodies['list:stock.keyFigures']).toEqual({ schemaVersion: 1, shown: false })
    expect(bodies['detail:stock.openPoints']).toEqual({ schemaVersion: 1, open: false })
    // No language either: the browser's last one is not this user's choice.
    expect(bodies.ui).toEqual({ schemaVersion: 1, sidebarCollapsed: true, density: 'default' })
  })

  it.each([
    ['stays on screen', false],
    ['is mounted anew, as in the shell', true],
  ])('signing in over a live session drops the change of the first one that still waited: a screen that %s', async (_, asInTheShell) => {
    const api = install({})
    renderWithProviders(<Door asInTheShell={asInTheShell} />, { queryClient: createQueryClient() })
    await waitFor(() => expect(desk()).toBe(ANNAS))

    await press('sort') // Anna's, and it waits half a second
    await press('Beat')
    await signedIn('beat')
    await settle(700)

    expect(desk()).toBe(DEFAULTS)
    expect(drawnFor('beat').filter((shown) => shown !== DEFAULTS)).toEqual([])
    expect(api.puts()).toEqual([])
  })
})

describe('whoever comes back (KAN-1655)', () => {
  it('sees their own layout in the first frame, before the server answers', async () => {
    const api = await annaWorkedHere({})
    await press('Beat')
    await signedIn('beat')
    await press('sign out')
    await signedIn('nobody')
    drawn = []
    let answer = () => {}
    api.server.hold = new Promise((resolve) => { answer = resolve })

    await press('Anna')
    await signedIn('anna')

    expect(drawnFor('anna')[0]).toBe(ANNAS)
    answer()
    await settle()
    expect(new Set(drawnFor('anna'))).toEqual(new Set([ANNAS]))
  })
})

describe('the language (KAN-438, KAN-104)', () => {
  it('the sign-in page speaks the one used last; a new user starts in the one the server names', async () => {
    await annaWorkedHere({ ui: { uiLanguage: 'it' } })
    expect(i18n.language).toBe('fr')
    expect(storedUiLanguage()).toBe('fr') // and so does the next page load

    await press('Beat')
    await signedIn('beat')

    await waitFor(() => expect(i18n.language).toBe('it'))
    await waitFor(() => expect(storedUiLanguage()).toBe('it'))
  })
})
