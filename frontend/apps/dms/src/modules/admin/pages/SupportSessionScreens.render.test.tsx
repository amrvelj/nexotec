// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useLocation } from 'react-router-dom'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend, status, type FakeBackend, type FakeRoute } from '../../../test/fakeBackend'
import gridSchemas from '../../../api/gridSchemas.json'
import { REQUEST_LIMIT_MS } from '../../../api/requestLimits'
import { PlatformUsersPage } from './PlatformUsersPage'
import { SupportSessionLogPage } from './SupportSessionLogPage'

/** The log's own reads: the «Alle» tab's count is a one-row read of its own (KAN-1207). */
const logReads = (backend: FakeBackend, path: RegExp) => backend.callsTo(path).filter((c) => c.params.get('limit') !== '1')

// KAN-221 PR-6 — the support-session log (the manager's, FR-A-15) and the
// Platform users panel (staff, grant and revoke; ADR-188).

vi.mock('@tanstack/react-virtual', () => ({
  useVirtualizer: ({ count, estimateSize }: { count: number; estimateSize: () => number }) => {
    const size = estimateSize()
    return {
      getVirtualItems: () => Array.from({ length: count }, (_, index) => ({ index, key: index, start: index * size, size })),
      getTotalSize: () => count * size,
      measure: () => {},
    }
  },
}))

afterEach(() => {
  cleanup()
  window.localStorage.clear()
})

function LocationProbe() {
  const location = useLocation()
  return <div data-testid="location-search">{location.search}</div>
}

// KAN-1231: each log's served grid schema, as the backend serves it.
const BETRIEB_SCHEMA: FakeRoute = {
  method: 'GET',
  match: /\/dealerships\/[^/]+\/support-sessions\/grid-schema$/,
  handler: () => gridSchemas['/v1/dealerships/{dealership_id}/support-sessions'],
}
const PLATFORM_SCHEMA: FakeRoute = {
  method: 'GET',
  match: /\/platform\/support-sessions\/grid-schema$/,
  handler: () => gridSchemas['/v1/platform/support-sessions'],
}

function entry(overrides: Record<string, unknown> = {}) {
  return {
    id: 'ss-1',
    staffUserId: 'staff-1',
    targetUserId: 'user-2',
    dealershipId: 'd-1',
    reason: 'Die Offerte druckt das Logo nicht — Ticket 4712.',
    startedAt: '2026-11-20T09:00:00Z',
    expiresAt: '2026-11-20T10:00:00Z',
    endedAt: '2026-11-20T09:20:00Z',
    endedBy: 'user',
    active: false,
    staffName: 'Petra Support',
    targetUserName: 'Beat Verkauf',
    dealershipName: 'Garage Nord AG',
    ...overrides,
  }
}

function staff(overrides: Record<string, unknown> = {}) {
  return {
    id: 'staff-2',
    firstName: 'Marco',
    lastName: 'Hilfe',
    email: 'marco@nexotec.example',
    status: 'active',
    version: 4,
    homeDealershipId: 'platform',
    homeDealershipName: 'Nexotec',
    inPlatformTenant: true,
    mfaEnrolled: true,
    runningSupportSessionId: null,
    ...overrides,
  }
}

describe('SupportSessionLogPage (manager)', () => {
  it("reads the active Betrieb's log newest first and says how each session ended", async () => {
    const backend = installFakeBackend([
      BETRIEB_SCHEMA,
      {
        method: 'GET',
        match: /\/dealerships\/[^/]+\/support-sessions$/,
        handler: () => ({
          items: [entry({ id: 'ss-2', active: true, endedAt: null, endedBy: null }), entry()],
          nextCursor: null,
          total: 2,
          totalIsEstimate: false,
        }),
      },
    ])
    renderWithProviders(<SupportSessionLogPage />, { route: '/administration/advanced/support-sessions' })
    const grid = await screen.findByRole('table', { name: i18n.t('supportSessions.log.ariaLabel') })
    expect(await within(grid).findByText(i18n.t('supportSessions.log.state.running'))).toBeInTheDocument()
    expect(within(grid).getByText(i18n.t('supportSessions.log.state.user'))).toBeInTheDocument()
    expect(within(grid).getAllByText('Petra Support')).toHaveLength(2)
    const [call] = logReads(backend, /\/support-sessions$/)
    expect(call.params.get('sort')).toBe('startedAt:desc')
  })

  it('says a refusal for a user who does not manage the Betrieb', async () => {
    installFakeBackend([
      { method: 'GET', match: /\/dealerships\/[^/]+\/support-sessions\/grid-schema$/, handler: () => status(403, { error: { code: 'forbidden', message: 'no' } }) },
      { method: 'GET', match: /\/dealerships\/[^/]+\/support-sessions$/, handler: () => status(403, { error: { code: 'forbidden', message: 'no' } }) },
    ])
    renderWithProviders(<SupportSessionLogPage />, { route: '/administration/advanced/support-sessions' })
    expect(await screen.findByText(i18n.t('supportSessions.log.forbidden.title'))).toBeInTheDocument()
  })

  it('every session column sorts on the server, the state and the names included (KAN-947)', async () => {
    const backend = installFakeBackend([
      BETRIEB_SCHEMA,
      { method: 'GET', match: /\/dealerships\/[^/]+\/support-sessions$/, handler: () => ({ items: [entry()], nextCursor: null, total: 1, totalIsEstimate: false }) },
    ])
    renderWithProviders(<SupportSessionLogPage />, { route: '/administration/advanced/support-sessions' })
    const grid = await screen.findByRole('table', { name: i18n.t('supportSessions.log.ariaLabel') })
    await within(grid).findByText('Petra Support')
    for (const [column, field] of [
      ['reason', 'reason'],
      ['state', 'state'],
      ['staff', 'staffName'],
      ['user', 'targetUserName'],
    ] as const) {
      await userEvent.click(within(grid).getByText(i18n.t(`supportSessions.log.columns.${column}`)))
      await vi.waitFor(() => expect(logReads(backend, /\/support-sessions$/).at(-1)?.params.get('sort')).toBe(`${field}:asc`))
    }
  })

  it('a header click writes the sort to the URL under its own key (KAN-1240)', async () => {
    const backend = installFakeBackend([
      BETRIEB_SCHEMA,
      { method: 'GET', match: /\/dealerships\/[^/]+\/support-sessions$/, handler: () => ({ items: [entry()], nextCursor: null, total: 1, totalIsEstimate: false }) },
    ])
    renderWithProviders(
      <>
        <LocationProbe />
        <SupportSessionLogPage />
      </>,
      { route: '/administration/advanced/support-sessions' },
    )
    const grid = await screen.findByRole('table', { name: i18n.t('supportSessions.log.ariaLabel') })
    await within(grid).findByText('Petra Support')
    await userEvent.click(within(grid).getByText(i18n.t('supportSessions.log.columns.staff')))
    await vi.waitFor(() => expect(screen.getByTestId('location-search').textContent).toContain('sessionSort=staffName%3Aasc'))
    expect(logReads(backend, /\/support-sessions$/).at(-1)?.params.get('sort')).toBe('staffName:asc')
    // Never the page's own `sort` key.
    expect(new URLSearchParams(screen.getByTestId('location-search').textContent ?? '').get('sort')).toBeNull()
  })

  it('a link with the sort key opens sorted (KAN-1240)', async () => {
    const backend = installFakeBackend([
      BETRIEB_SCHEMA,
      { method: 'GET', match: /\/dealerships\/[^/]+\/support-sessions$/, handler: () => ({ items: [entry()], nextCursor: null, total: 1, totalIsEstimate: false }) },
    ])
    renderWithProviders(<SupportSessionLogPage />, { route: '/administration/advanced/support-sessions?sessionSort=state:desc' })
    const grid = await screen.findByRole('table', { name: i18n.t('supportSessions.log.ariaLabel') })
    await within(grid).findByText('Petra Support')
    const calls = logReads(backend, /\/support-sessions$/)
    expect(calls.length).toBeGreaterThan(0)
    expect(calls.every((call) => call.params.get('sort') === 'state:desc')).toBe(true)
    const stateHeader = within(grid)
      .getAllByRole('columnheader')
      .find((h) => h.textContent === i18n.t('supportSessions.log.columns.state'))
    expect(stateHeader?.getAttribute('aria-sort')).toBe('descending')
  })

  it('takes its filter fields from the served schema and sends a filter as field:condition:value (KAN-1231)', async () => {
    const backend = installFakeBackend([
      BETRIEB_SCHEMA,
      { method: 'GET', match: /\/dealerships\/[^/]+\/support-sessions$/, handler: () => ({ items: [entry()], nextCursor: null, total: 1, totalIsEstimate: false }) },
    ])
    const filters = JSON.stringify([{ id: 'p1', fieldId: 'state', type: 'select', condition: 'is', value: 'running' }])
    renderWithProviders(<SupportSessionLogPage />, { route: `/administration/advanced/support-sessions?sessionFilters=${encodeURIComponent(filters)}` })
    const grid = await screen.findByRole('table', { name: i18n.t('supportSessions.log.ariaLabel') })
    await within(grid).findByText('Petra Support')
    // The log waited for the schema, so the filter from the link went out with the first page.
    const calls = logReads(backend, /\/dealerships\/[^/]+\/support-sessions$/)
    expect(calls.every((call) => call.params.getAll('filter').join() === 'state:is:running')).toBe(true)
    expect(backend.callsTo(/\/support-sessions\/grid-schema$/)).toHaveLength(1)
  })

  it('a field the Betrieb\'s schema does not serve is neither sent nor shown (ADR-102)', async () => {
    const backend = installFakeBackend([
      BETRIEB_SCHEMA,
      { method: 'GET', match: /\/dealerships\/[^/]+\/support-sessions$/, handler: () => ({ items: [entry()], nextCursor: null, total: 1, totalIsEstimate: false }) },
    ])
    const filters = JSON.stringify([{ id: 'p1', fieldId: 'dealershipName', type: 'text', condition: 'contains', value: 'Nord' }])
    renderWithProviders(<SupportSessionLogPage />, { route: `/administration/advanced/support-sessions?sessionFilters=${encodeURIComponent(filters)}` })
    const grid = await screen.findByRole('table', { name: i18n.t('supportSessions.log.ariaLabel') })
    await within(grid).findByText('Petra Support')
    expect(logReads(backend, /\/dealerships\/[^/]+\/support-sessions$/).at(-1)?.params.getAll('filter')).toEqual([])
  })

  it('a header the schema does not sort sends no sort (KAN-1231)', async () => {
    const schema = gridSchemas['/v1/dealerships/{dealership_id}/support-sessions']
    const backend = installFakeBackend([
      {
        ...BETRIEB_SCHEMA,
        handler: () => ({ fields: schema.fields.map((f) => (f.field === 'reason' ? { ...f, sortable: false } : f)) }),
      },
      { method: 'GET', match: /\/dealerships\/[^/]+\/support-sessions$/, handler: () => ({ items: [entry()], nextCursor: null, total: 1, totalIsEstimate: false }) },
    ])
    renderWithProviders(<SupportSessionLogPage />, { route: '/administration/advanced/support-sessions' })
    const grid = await screen.findByRole('table', { name: i18n.t('supportSessions.log.ariaLabel') })
    await within(grid).findByText('Petra Support')
    await userEvent.click(within(grid).getByText(i18n.t('supportSessions.log.columns.reason')))
    await userEvent.click(within(grid).getByText(i18n.t('supportSessions.log.columns.state')))
    await vi.waitFor(() => expect(logReads(backend, /\/support-sessions$/).at(-1)?.params.get('sort')).toBe('state:asc'))
    expect(logReads(backend, /\/support-sessions$/).some((call) => call.params.get('sort')?.startsWith('reason'))).toBe(false)
  })
})

const PLATFORM_ROUTES: FakeRoute[] = [
  PLATFORM_SCHEMA,
  {
    method: 'GET',
    match: /\/platform\/support-sessions$/,
    handler: () => ({ items: [entry()], nextCursor: null, total: 1, totalIsEstimate: false }),
  },
]

describe('PlatformUsersPage (staff)', () => {
  it('lists staff with the second factor, a legacy holder and a running session', async () => {
    installFakeBackend([
      {
        method: 'GET',
        match: /\/platform\/staff$/,
        handler: () => ({
          items: [
            staff(),
            staff({ id: 'staff-3', firstName: 'Alt', lastName: 'Konto', inPlatformTenant: false, homeDealershipName: 'Garage Nord AG', mfaEnrolled: false, runningSupportSessionId: 'ss-9' }),
          ],
          nextCursor: null,
        }),
      },
      ...PLATFORM_ROUTES,
    ])
    renderWithProviders(<PlatformUsersPage />, { route: '/platform/users' })
    const grid = await screen.findByRole('table', { name: i18n.t('supportSessions.staff.ariaLabel') })
    expect(await within(grid).findByText('Marco Hilfe')).toBeInTheDocument()
    expect(within(grid).getByText(i18n.t('supportSessions.staff.home.legacy', { name: 'Garage Nord AG' }))).toBeInTheDocument()
    expect(within(grid).getByText(i18n.t('supportSessions.staff.mfa.no'))).toBeInTheDocument()
    expect(within(grid).getByText(i18n.t('supportSessions.staff.session.running'))).toBeInTheDocument()
    // Below: the log of every Betrieb, naming the Betrieb.
    const log = await screen.findByRole('table', { name: i18n.t('supportSessions.log.ariaLabel') })
    expect(await within(log).findByText('Garage Nord AG')).toBeInTheDocument()
  })

  it("the platform-wide log sorts by the Betrieb on the server (KAN-947)", async () => {
    const backend = installFakeBackend([
      { method: 'GET', match: /\/platform\/staff$/, handler: () => ({ items: [staff()], nextCursor: null }) },
      ...PLATFORM_ROUTES,
    ])
    renderWithProviders(<PlatformUsersPage />, { route: '/platform/users' })
    const log = await screen.findByRole('table', { name: i18n.t('supportSessions.log.ariaLabel') })
    await within(log).findByText('Garage Nord AG')
    await userEvent.click(within(log).getByText(i18n.t('supportSessions.log.columns.dealership')))
    await vi.waitFor(() =>
      expect(logReads(backend, /\/platform\/support-sessions$/).at(-1)?.params.get('sort')).toBe('dealershipName:asc'),
    )
  })

  it('the platform-wide log filters by the Betrieb, from its own schema (KAN-1231)', async () => {
    const backend = installFakeBackend([
      { method: 'GET', match: /\/platform\/staff$/, handler: () => ({ items: [staff()], nextCursor: null }) },
      ...PLATFORM_ROUTES,
    ])
    const filters = JSON.stringify([{ id: 'p1', fieldId: 'dealershipName', type: 'text', condition: 'contains', value: 'Nord' }])
    renderWithProviders(<PlatformUsersPage />, { route: `/platform/users?sessionFilters=${encodeURIComponent(filters)}` })
    const log = await screen.findByRole('table', { name: i18n.t('supportSessions.log.ariaLabel') })
    await within(log).findByText('Garage Nord AG')
    expect(backend.callsTo(/\/platform\/support-sessions\/grid-schema$/)).toHaveLength(1)
    expect(logReads(backend, /\/platform\/support-sessions$/).at(-1)?.params.getAll('filter')).toEqual(['dealershipName:contains:Nord'])
  })

  it('grants access: a new staff account, invited by e-mail', async () => {
    const backend = installFakeBackend([
      { method: 'GET', match: /\/platform\/staff$/, handler: () => ({ items: [staff()], nextCursor: null }) },
      { method: 'POST', match: /\/platform\/staff$/, handler: (req) => staff({ id: 'staff-9', ...(req.body as object), status: 'invited' }) },
      ...PLATFORM_ROUTES,
    ])
    renderWithProviders(<PlatformUsersPage />, { route: '/platform/users' })
    await userEvent.click(await screen.findByRole('button', { name: i18n.t('supportSessions.staff.grant') }))
    const dialog = await screen.findByRole('dialog')
    await userEvent.type(within(dialog).getByLabelText(new RegExp(i18n.t('supportSessions.staff.grantDialog.firstName'))), 'Neu')
    await userEvent.type(within(dialog).getByLabelText(new RegExp(i18n.t('supportSessions.staff.grantDialog.lastName'))), 'Staff')
    await userEvent.type(within(dialog).getByLabelText(new RegExp(`^${i18n.t('supportSessions.staff.grantDialog.email')}`)), 'neu@nexotec.example')
    await userEvent.click(within(dialog).getByRole('button', { name: i18n.t('supportSessions.staff.grantDialog.submit') }))
    expect(await screen.findByText(i18n.t('supportSessions.staff.grantDialog.done', { email: 'neu@nexotec.example' }))).toBeInTheDocument()
    expect(backend.callsTo(/\/platform\/staff$/, 'POST')[0].body).toEqual({ firstName: 'Neu', lastName: 'Staff', email: 'neu@nexotec.example' })
  })

  it('a refused grant says so in the dialog and keeps what was typed (KAN-1782)', async () => {
    let answers = 0
    const backend = installFakeBackend([
      { method: 'GET', match: /\/platform\/staff$/, handler: () => ({ items: [staff()], nextCursor: null }) },
      {
        method: 'POST',
        match: /\/platform\/staff$/,
        handler: (req) => {
          answers += 1
          if (answers === 1) return status(409, { error: { code: 'conflict', message: 'x', details: null } })
          return staff({ id: 'staff-9', ...(req.body as object), status: 'invited' })
        },
      },
      ...PLATFORM_ROUTES,
    ])
    renderWithProviders(<PlatformUsersPage />, { route: '/platform/users' })
    const open = await screen.findByRole('button', { name: i18n.t('supportSessions.staff.grant') })
    await userEvent.click(open)
    let dialog = await screen.findByRole('dialog')
    const field = (key: string) => within(dialog).getByLabelText(new RegExp(`^${i18n.t(`supportSessions.staff.grantDialog.${key}`)}`))
    await userEvent.type(field('firstName'), 'Neu')
    await userEvent.type(field('lastName'), 'Staff')
    await userEvent.type(field('email'), 'neu@nexotec.example')
    const submit = () => userEvent.click(within(dialog).getByRole('button', { name: i18n.t('supportSessions.staff.grantDialog.submit') }))
    await submit()

    expect(await within(dialog).findByRole('alert')).toHaveTextContent(i18n.t('supportSessions.staff.grantDialog.error'))
    expect(screen.getAllByText(i18n.t('supportSessions.staff.grantDialog.error'))).toHaveLength(1)
    expect(field('firstName')).toHaveValue('Neu')
    expect(field('email')).toHaveValue('neu@nexotec.example')

    // The next opening starts without the old refusal; the next answer is said on the page, as before.
    await userEvent.click(within(dialog).getByRole('button', { name: i18n.t('common.cancel') }))
    await vi.waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    await userEvent.click(open)
    dialog = await screen.findByRole('dialog')
    expect(within(dialog).queryByRole('alert')).toBeNull()
    await submit()
    expect(await screen.findByText(i18n.t('supportSessions.staff.grantDialog.done', { email: 'neu@nexotec.example' }))).toBeInTheDocument()
    await vi.waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    expect(backend.callsTo(/\/platform\/staff$/, 'POST')).toHaveLength(2)
  })

  // KAN-1830: «Der Zugang konnte nicht erteilt werden.» said nothing of why; the address is the likeliest reason.
  it('a grant refused for a taken e-mail address says so in the dialog, naming no Betrieb', async () => {
    installFakeBackend([
      { method: 'GET', match: /\/platform\/staff$/, handler: () => ({ items: [staff()], nextCursor: null }) },
      {
        method: 'POST',
        match: /\/platform\/staff$/,
        handler: () =>
          status(409, {
            error: {
              code: 'conflict',
              message: 'A user with this email address already exists.',
              details: { reason: 'user_email_taken', field: 'email', email: 'neu@nexotec.example' },
            },
          }),
      },
      ...PLATFORM_ROUTES,
    ])
    renderWithProviders(<PlatformUsersPage />, { route: '/platform/users' })
    await userEvent.click(await screen.findByRole('button', { name: i18n.t('supportSessions.staff.grant') }))
    const dialog = await screen.findByRole('dialog')
    const field = (key: string) => within(dialog).getByLabelText(new RegExp(`^${i18n.t(`supportSessions.staff.grantDialog.${key}`)}`))
    await userEvent.type(field('firstName'), 'Neu')
    await userEvent.type(field('lastName'), 'Staff')
    await userEvent.type(field('email'), 'neu@nexotec.example')
    await userEvent.click(within(dialog).getByRole('button', { name: i18n.t('supportSessions.staff.grantDialog.submit') }))

    const alert = await within(dialog).findByRole('alert')
    expect(alert).toHaveTextContent(i18n.t('apiRefusal.reasons.user_email_taken'))
    expect(alert).not.toHaveTextContent(i18n.t('supportSessions.staff.grantDialog.error'))
    expect(alert).not.toHaveTextContent(/already exists|Betrieb/)
    expect(field('email')).toHaveValue('neu@nexotec.example')
  })

  it('a refusal that comes after its dialog was left is said on the page, never in the dialog opened since (KAN-1782)', async () => {
    let refuse = () => {}
    const backend = installFakeBackend([
      { method: 'GET', match: /\/platform\/staff$/, handler: () => ({ items: [staff()], nextCursor: null }) },
      {
        method: 'POST',
        match: /\/platform\/staff$/,
        handler: () => new Promise((resolve) => (refuse = () => resolve(status(409, { error: { code: 'conflict', message: 'x', details: null } })))),
      },
      ...PLATFORM_ROUTES,
    ])
    renderWithProviders(<PlatformUsersPage />, { route: '/platform/users' })
    const open = await screen.findByRole('button', { name: i18n.t('supportSessions.staff.grant') })
    await userEvent.click(open)
    const dialog = await screen.findByRole('dialog')
    for (const [key, value] of [['firstName', 'Neu'], ['lastName', 'Staff'], ['email', 'neu@nexotec.example']]) {
      await userEvent.type(within(dialog).getByLabelText(new RegExp(`^${i18n.t(`supportSessions.staff.grantDialog.${key}`)}`)), value)
    }
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'], shouldAdvanceTime: true })
    try {
      const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
      await user.click(within(dialog).getByRole('button', { name: i18n.t('supportSessions.staff.grantDialog.submit') }))
      await vi.waitFor(() => expect(backend.callsTo(/\/platform\/staff$/, 'POST')).toHaveLength(1))
      // The dialog lets go after 30 seconds (ADR-466); the invitation's mail server may take longer.
      await act(() => vi.advanceTimersByTimeAsync(REQUEST_LIMIT_MS))
      await user.click(within(dialog).getByRole('button', { name: i18n.t('common.cancel') }))
      await vi.waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
      await user.click(open)
      const next = await screen.findByRole('dialog')
      refuse()
      const said = await screen.findByText(i18n.t('supportSessions.staff.grantDialog.error'))
      expect(next).not.toContainElement(said)
    } finally {
      vi.useRealTimers()
    }
  })

  it('revokes access with a reason and If-Match; a refusal is said in the dialog, in the UI language, and the reason stays', async () => {
    const backend = installFakeBackend([
      { method: 'GET', match: /\/platform\/staff$/, handler: () => ({ items: [staff()], nextCursor: null }) },
      {
        method: 'POST',
        match: /\/platform\/staff\/staff-2\/revoke$/,
        handler: () => status(422, { error: { code: 'unprocessable', message: 'x', details: { reason: 'last_platform_admin' } } }),
      },
      ...PLATFORM_ROUTES,
    ])
    renderWithProviders(<PlatformUsersPage />, { route: '/platform/users' })
    const grid = await screen.findByRole('table', { name: i18n.t('supportSessions.staff.ariaLabel') })
    await within(grid).findByText('Marco Hilfe')
    const [menu] = within(grid).getAllByRole('button', { name: i18n.t('common.rowActionsLabel') })
    await userEvent.click(menu)
    await userEvent.click(await screen.findByRole('menuitem', { name: i18n.t('supportSessions.staff.rowMenu.revoke') }))
    const dialog = await screen.findByRole('dialog')
    const submit = within(dialog).getByRole('button', { name: i18n.t('supportSessions.staff.revokeDialog.submit') })
    // KAN-847: without a reason the submit says so and sends nothing.
    await userEvent.click(submit)
    expect(await within(dialog).findByText(i18n.t('supportSessions.staff.revokeDialog.missing.reason'))).toBeInTheDocument()
    expect(backend.callsTo(/\/revoke$/, 'POST')).toHaveLength(0)
    await userEvent.type(within(dialog).getByLabelText(new RegExp(i18n.t('supportSessions.staff.revokeDialog.reason'))), 'Austritt')
    await userEvent.click(submit)
    expect(await within(dialog).findByRole('alert')).toHaveTextContent(i18n.t('apiRefusal.reasons.last_platform_admin'))
    expect(screen.getAllByText(i18n.t('apiRefusal.reasons.last_platform_admin'))).toHaveLength(1)
    expect(within(dialog).getByLabelText(new RegExp(i18n.t('supportSessions.staff.revokeDialog.reason')))).toHaveValue('Austritt')
    const [call] = backend.callsTo(/\/revoke$/, 'POST')
    expect(call.body).toEqual({ reason: 'Austritt' })
    expect(call.headers.get('If-Match')).toBe('4')

  })

  it('sends the version of the holder the dialog shows: the one it was opened with, and after a refusal the re-read one (KAN-1782)', async () => {
    let holder = staff({ version: 4, inPlatformTenant: false, homeDealershipName: 'Garage Nord AG' })
    const backend = installFakeBackend([
      { method: 'GET', match: /\/platform\/staff$/, handler: () => ({ items: [holder], nextCursor: null }) },
      {
        method: 'POST',
        match: /\/platform\/staff\/staff-2\/revoke$/,
        handler: (req) => {
          if (req.headers.get('If-Match') === '6') return { endedSessions: 0 }
          holder = staff({ version: 6, inPlatformTenant: true })
          return status(409, { error: { code: 'conflict', message: 'x', details: { currentVersion: 6 } } })
        },
      },
      ...PLATFORM_ROUTES,
    ])
    const { queryClient } = renderWithProviders(<PlatformUsersPage />, { route: '/platform/users' })
    const grid = await screen.findByRole('table', { name: i18n.t('supportSessions.staff.ariaLabel') })
    await within(grid).findByText('Marco Hilfe')
    await userEvent.click(within(grid).getAllByRole('button', { name: i18n.t('common.rowActionsLabel') })[0])
    await userEvent.click(await screen.findByRole('menuitem', { name: i18n.t('supportSessions.staff.rowMenu.revoke') }))
    const dialog = await screen.findByRole('dialog')
    const name = 'Marco Hilfe'
    const opened = i18n.t('supportSessions.staff.revokeDialog.bodyLegacy', { name, home: holder.homeDealershipName })
    expect(within(dialog).getByText(opened)).toBeInTheDocument()

    // Somebody changes the holder and the list is re-read under the open dialog; then a second change comes.
    holder = staff({ version: 5, inPlatformTenant: true })
    await act(() => queryClient.invalidateQueries())
    expect(backend.callsTo(/\/platform\/staff$/, 'GET').length).toBeGreaterThan(1)
    expect(within(dialog).getByText(opened)).toBeInTheDocument()
    await userEvent.type(within(dialog).getByLabelText(new RegExp(i18n.t('supportSessions.staff.revokeDialog.reason'))), 'Austritt')
    const submit = () => userEvent.click(within(dialog).getByRole('button', { name: i18n.t('supportSessions.staff.revokeDialog.submit') }))
    await submit()

    expect(await within(dialog).findByRole('alert')).toHaveTextContent(i18n.t('apiRefusal.staleVersion'))
    expect(await within(dialog).findByText(i18n.t('supportSessions.staff.revokeDialog.bodyPlatform', { name }))).toBeInTheDocument()
    await submit()
    expect(await screen.findByText(i18n.t('supportSessions.staff.revokeDialog.done', { name }))).toBeInTheDocument()
    await vi.waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    expect(backend.callsTo(/\/revoke$/, 'POST').map((call) => call.headers.get('If-Match'))).toEqual(['4', '6'])
  })

  it('a grant without names or e-mail says what is missing and sends nothing (KAN-847)', async () => {
    const backend = installFakeBackend([
      { method: 'GET', match: /\/platform\/staff$/, handler: () => ({ items: [staff()], nextCursor: null }) },
      { method: 'POST', match: /\/platform\/staff$/, handler: (req) => staff({ id: 'staff-9', ...(req.body as object), status: 'invited' }) },
      ...PLATFORM_ROUTES,
    ])
    renderWithProviders(<PlatformUsersPage />, { route: '/platform/users' })
    await userEvent.click(await screen.findByRole('button', { name: i18n.t('supportSessions.staff.grant') }))
    const dialog = await screen.findByRole('dialog')
    await userEvent.type(within(dialog).getByLabelText(new RegExp(i18n.t('supportSessions.staff.grantDialog.firstName'))), 'Neu')
    await userEvent.click(within(dialog).getByRole('button', { name: i18n.t('supportSessions.staff.grantDialog.submit') }))
    expect(await within(dialog).findByText(i18n.t('supportSessions.staff.grantDialog.missing.lastName'))).toBeInTheDocument()
    expect(within(dialog).getByText(i18n.t('supportSessions.staff.grantDialog.missing.email'))).toBeInTheDocument()
    expect(within(dialog).queryByText(i18n.t('supportSessions.staff.grantDialog.missing.firstName'))).not.toBeInTheDocument()
    expect(backend.callsTo(/\/platform\/staff$/, 'POST')).toHaveLength(0)
  })

  it('says a refusal for a user who is not staff', async () => {
    installFakeBackend([
      { method: 'GET', match: /\/platform\/staff$/, handler: () => status(403, { error: { code: 'forbidden', message: 'no' } }) },
      ...PLATFORM_ROUTES,
    ])
    renderWithProviders(<PlatformUsersPage />, { route: '/platform/users' })
    expect(await screen.findByText(i18n.t('supportSessions.staff.forbidden.title'))).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: i18n.t('supportSessions.staff.grant') })).not.toBeInTheDocument()
  })
})
