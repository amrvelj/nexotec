// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { mirrorKey } from '../../../test/SignedIn'
import { installFakeBackend, status, type FakeBackend } from '../../../test/fakeBackend'
import { location } from '../../../test/fixtures'
import { UsersListPage } from './UsersListPage'
import gridSchemas from '../../../api/gridSchemas.json'
import { SavedViewUrlProbe, expectViewInUrl, seedSavedView } from '../../../test/savedViewUrl'

// KAN-200 — Dealer Administration › Users: the list shows each person's
// status (an expired invitation as such, FR-A-11), the manager flag and the
// last login; the row menu carries edit, resend, suspend and deactivate and
// never a delete (A-RULE-5); a non-manager is told the screen is the
// manager's (the API's 403), never shown an empty grid.

// jsdom has no layout, so TanStack Virtual windows down to zero rows; the
// repo's grid tests render every row through this mock.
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

const DEALERSHIP = 'dealership-1'

function user(overrides: Record<string, unknown>) {
  return {
    id: 'u-1',
    dealershipId: DEALERSHIP,
    firstName: 'Anna',
    lastName: 'Keller',
    email: 'anna@example.ch',
    phone: null,
    role: 'sales',
    accessRoles: ['sales', 'inventory'],
    isDealerManager: true,
    employmentStatus: 'active',
    authIdentityId: 'local:u-1',
    status: 'active',
    version: 1,
    createdAt: '2026-01-01T00:00:00Z',
    updatedAt: '2026-01-01T00:00:00Z',
    createdBy: null,
    updatedBy: null,
    directDial: null,
    employeeNumber: null,
    department: null,
    lineManagerUserId: null,
    salesAdvisorCode: null,
    commissionRelevant: false,
    validFrom: null,
    validTo: null,
    invitedAt: '2026-01-01T00:00:00Z',
    lastLoginAt: '2026-10-18T08:30:00Z',
    deactivatedAt: null,
    deactivationReason: null,
    hasSignatureImage: false,
    correspondenceLanguage: null,
    signatureBlock: null,
    invitationExpiresAt: null,
    primaryLocationId: 'loc-1',
    additionalLocationIds: [],
    ...overrides,
  }
}

const user3 = (overrides: Record<string, unknown>) =>
  user({ id: 'u-3', firstName: 'Carla', lastName: 'Gross', email: 'carla@example.ch', isDealerManager: false, status: 'deactivated', deactivatedAt: '2026-09-30T10:00:00Z', deactivationReason: 'left', accessRoles: ['sales'], ...overrides })

const USERS = [
  user({}),
  user({ id: 'u-2', firstName: 'Beat', lastName: 'Frei', email: 'beat@example.ch', isDealerManager: false, status: 'invited', invitationExpiresAt: '2020-01-01T00:00:00Z', lastLoginAt: null, accessRoles: ['aftersales'] }),
  user3({}),
]

function routes() {
  return [
    { method: 'GET', match: /\/dealerships\/dealership-1\/users$/, handler: () => ({ items: USERS, nextCursor: null }) },
    { method: 'GET', match: /\/dealerships\/dealership-1\/locations$/, handler: () => ({ items: [location()] }) },
  ]
}

/** The list's own requests (50 a page) — the colleagues' pickers read the same endpoint 100 a page. */
const SCHEMA_FIELDS = gridSchemas['/v1/dealerships/{dealership_id}/users'].fields.map((f) => f.field)

function listCalls(backend: FakeBackend) {
  return backend.callsTo(/\/dealerships\/dealership-1\/users$/, 'GET').filter((c) => c.params.get('limit') === '50')
}

describe('UsersListPage (KAN-200)', () => {
  it('lists the people with their status, manager flag, location and last login', async () => {
    installFakeBackend(routes())
    renderWithProviders(<UsersListPage />, { route: '/administration/business/users' })

    expect(await screen.findByText('Anna Keller')).toBeInTheDocument()
    expect(screen.getByText('Beat Frei')).toBeInTheDocument()
    expect(screen.getByText('Carla Gross')).toBeInTheDocument()
    // Status, German UI: an invitation past its expiry reads as such.
    const grid = within(screen.getByRole('table'))
    expect(grid.getByText('Aktiv')).toBeInTheDocument()
    expect(grid.getByText('Einladung abgelaufen')).toBeInTheDocument()
    expect(grid.getByText('Deaktiviert')).toBeInTheDocument()
    // The manager flag, once; access shows the primary role plus the count.
    expect(screen.getAllByText('Betriebs-Admin')).toHaveLength(2) // the column header and Anna's badge
    expect(screen.getByText('Verkauf +1')).toBeInTheDocument()
    expect(screen.getByText('Aftersales')).toBeInTheDocument()
    expect(grid.getAllByText('Zürich Nord')).toHaveLength(3)
  })

  it('opens a person’s own page from the row and from «Öffnen» (KAN-1872)', async () => {
    const user = userEvent.setup()
    installFakeBackend(routes())
    renderWithProviders(<UsersListPage />, { route: '/administration/business/users' })
    await screen.findByText('Carla Gross')
    const hrefs = [...screen.getByRole('table').querySelectorAll('a[href]')].map((link) => link.getAttribute('href'))
    // A deactivated person's too.
    expect(hrefs).toEqual(expect.arrayContaining(['/administration/business/users/u-1', '/administration/business/users/u-3']))
    await user.click(screen.getAllByRole('button', { name: 'Zeilenaktionen' })[0])
    const items = (await screen.findAllByRole('menuitem')).map((item) => item.textContent)
    expect(items.slice(0, 3)).toEqual(['Öffnen', 'In neuem Tab öffnen', 'Link kopieren'])
  })

  it('offers edit, resend, suspend and deactivate in the row menu and no delete', async () => {
    const user = userEvent.setup()
    installFakeBackend(routes())
    renderWithProviders(<UsersListPage />, { route: '/administration/business/users' })
    await screen.findByText('Beat Frei')

    const menus = screen.getAllByRole('button', { name: 'Zeilenaktionen' })
    await user.click(menus[1]) // Beat, invited
    const menu = await screen.findByRole('menu')
    expect(within(menu).getByText('Bearbeiten')).toBeInTheDocument()
    expect(within(menu).getByText('Einladung erneut senden')).toBeInTheDocument()
    // The lifecycle (Users → Lifecycle): an invited user is never activated
    // or suspended by hand — the entry stays, disabled, and says why.
    expect(within(menu).getByText('Sperren')).toBeInTheDocument()
    expect(within(menu).getByText('Nur ein aktiver Benutzer kann gesperrt werden')).toBeInTheDocument()
    expect(within(menu).queryByText('Reaktivieren')).not.toBeInTheDocument()
    expect(within(menu).getByText('Offene Vorgänge übergeben')).toBeInTheDocument()
    expect(within(menu).getByText('Deaktivieren')).toBeInTheDocument()
    expect(within(menu).queryByText(/löschen/i)).not.toBeInTheDocument()
    expect(within(menu).queryByText(/delete/i)).not.toBeInTheDocument()
  })

  it('reactivates a deactivated user and opens the hand-over for what they still own', async () => {
    const user = userEvent.setup()
    const backend = installFakeBackend([
      ...routes(),
      { method: 'PATCH', match: /\/users\/u-3$/, handler: () => user3({}) },
      { method: 'GET', match: /\/users\/u-3\/ownership$/, handler: () => ({ groups: [], modules: ['contact', 'sales'] }) },
    ])
    renderWithProviders(<UsersListPage />, { route: '/administration/business/users' })
    await screen.findByText('Carla Gross')

    await user.click(screen.getAllByRole('button', { name: 'Zeilenaktionen' })[2]) // Carla, deactivated
    const menu = await screen.findByRole('menu')
    expect(within(menu).queryByText('Sperren')).not.toBeInTheDocument()
    await user.click(within(menu).getByText('Reaktivieren'))
    await waitFor(() => expect(backend.callsTo(/\/users\/u-3$/, 'PATCH')).toHaveLength(1))
    expect(backend.callsTo(/\/users\/u-3$/, 'PATCH')[0].body).toEqual({ status: 'active' })

    await user.click(screen.getAllByRole('button', { name: 'Zeilenaktionen' })[2])
    await user.click(await screen.findByText('Offene Vorgänge übergeben'))
    const dialog = within(await screen.findByRole('dialog'))
    expect(dialog.getByText('Offene Vorgänge von Carla Gross übergeben')).toBeInTheDocument()
  })

  it('says which hand-over a module failed after a deactivation, with the retry at hand', async () => {
    const user = userEvent.setup()
    installFakeBackend([
      ...routes(),
      { method: 'GET', match: /\/users\/u-2\/ownership$/, handler: () => ({ groups: [{ module: 'sales', group: 'offers', count: 1 }], modules: ['sales'] }) },
      {
        method: 'POST',
        match: /\/users\/u-2\/deactivate$/,
        handler: () => ({
          user: { ...USERS[1], status: 'deactivated', version: 2 },
          transfers: [],
          failed: [{ module: 'sales', group: 'offers', reason: 'module_failed', message: 'The module could not complete the hand-over; the error is in the log.' }],
        }),
      },
    ])
    renderWithProviders(<UsersListPage />, { route: '/administration/business/users' })
    await screen.findByText('Beat Frei')
    await user.click(screen.getAllByRole('button', { name: 'Zeilenaktionen' })[1])
    await user.click(await screen.findByText('Deaktivieren'))
    const dialog = within(await screen.findByRole('dialog'))
    await user.type(dialog.getByLabelText(/^Grund/), 'weg')
    await user.click(await dialog.findByRole('textbox', { name: 'Übergeben: Offene Offerten' }))
    await user.click(await screen.findByRole('option', { name: 'Nicht zuweisen (Warteschlange des Moduls)' }))
    await user.click(dialog.getByRole('button', { name: 'Deaktivieren' }))
    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent('Deaktiviert, aber nicht alles konnte übergeben werden')
    expect(alert).toHaveTextContent('Offene Offerten (Modul konnte die Übergabe nicht abschliessen')
    expect(alert).toHaveTextContent('Offene Vorgänge übergeben')
  })

  it('says which hand-over failed for a user who stays, without "deactivated"', async () => {
    const user = userEvent.setup()
    installFakeBackend([
      ...routes(),
      { method: 'GET', match: /\/users\/u-1\/ownership$/, handler: () => ({ groups: [{ module: 'contact', group: 'contacts', count: 1200 }], modules: ['contact'] }) },
      {
        method: 'POST',
        match: /\/users\/u-1\/ownership\/transfers$/,
        handler: () => ({ transfers: [], failed: [{ module: 'contact', group: 'contacts', reason: 'module_failed', message: 'The module could not complete the hand-over; the error is in the log.' }] }),
      },
    ])
    renderWithProviders(<UsersListPage />, { route: '/administration/business/users' })
    await screen.findByText('Anna Keller')
    await user.click(screen.getAllByRole('button', { name: 'Zeilenaktionen' })[0])
    await user.click(await screen.findByText('Offene Vorgänge übergeben'))
    const dialog = within(await screen.findByRole('dialog'))
    expect(await dialog.findByText("1'200")).toBeInTheDocument() // KAN-160: a count is formatted
    await user.click(await dialog.findByRole('textbox', { name: 'Übergeben: Betreute Kontakte' }))
    await user.click(await screen.findByRole('option', { name: 'Nicht zuweisen (Warteschlange des Moduls)' }))
    await user.click(dialog.getByRole('button', { name: 'Übergeben' }))
    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent('Nicht alles konnte übergeben werden')
    expect(alert).not.toHaveTextContent('Deaktiviert')
  })

  it('does not offer Edit on a deactivated user, and says why', async () => {
    const user = userEvent.setup()
    installFakeBackend(routes())
    renderWithProviders(<UsersListPage />, { route: '/administration/business/users' })
    await screen.findByText('Carla Gross')
    await user.click(screen.getAllByRole('button', { name: 'Zeilenaktionen' })[2])
    const menu = await screen.findByRole('menu')
    expect(within(menu).getByText('Bearbeiten').closest('button')).toBeDisabled()
    expect(within(menu).getByText('Deaktivierte Benutzer werden nicht bearbeitet — zuerst reaktivieren')).toBeInTheDocument()
    await user.keyboard('{Escape}')
    // ADR-061: the row click follows the menu — no editor for a deactivated user.
    await user.click(screen.getByText('Carla Gross'))
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('says a refused suspension in the UI language', async () => {
    const user = userEvent.setup()
    installFakeBackend([
      ...routes(),
      {
        method: 'PATCH',
        match: /\/users\/u-1$/,
        handler: () =>
          status(400, {
            error: {
              code: 'bad_request',
              message: 'This user is the last active manager of another dealership they are a member of — cannot deactivate them until that dealership has another manager.',
              details: { reason: 'last_manager_elsewhere' },
            },
          }),
      },
    ])
    renderWithProviders(<UsersListPage />, { route: '/administration/business/users' })
    await screen.findByText('Anna Keller')
    await user.click(screen.getAllByRole('button', { name: 'Zeilenaktionen' })[0])
    await user.click(await screen.findByText('Sperren'))
    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent('letzte aktive Betriebs-Admin eines anderen Betriebs')
    expect(alert).not.toHaveTextContent('last active manager')
  })

  it('says that reactivating an expired user removed the end date, never silently', async () => {
    const user = userEvent.setup()
    // Carla's window ended last year.
    installFakeBackend([
      { method: 'GET', match: /\/dealerships\/dealership-1\/users$/, handler: () => ({ items: [USERS[0], USERS[1], user3({ validTo: '2025-12-31' })], nextCursor: null }) },
      { method: 'GET', match: /\/dealerships\/dealership-1\/locations$/, handler: () => ({ items: [] }) },
      { method: 'PATCH', match: /\/users\/u-3$/, handler: () => user3({ status: 'active', validTo: null }) },
    ])
    renderWithProviders(<UsersListPage />, { route: '/administration/business/users' })
    await screen.findByText('Carla Gross')
    await user.click(screen.getAllByRole('button', { name: 'Zeilenaktionen' })[2])
    await user.click(await screen.findByText('Reaktivieren'))
    // Mantine's Alert is always role="alert": find the notice by its text.
    const notice = await screen.findByText(/Carla Gross ist wieder aktiv/)
    expect(notice).toHaveTextContent('31.12.2025')
    expect(notice).toHaveTextContent('Bearbeiten')
  })

  it('loads every colleague, page by page, for the pickers', async () => {
    const backend = installFakeBackend([
      {
        method: 'GET',
        match: /\/dealerships\/dealership-1\/users$/,
        handler: (req) => (req.params.get('cursor') === 'page-2' ? { items: [USERS[2]], nextCursor: null } : { items: [USERS[0], USERS[1]], nextCursor: 'page-2' }),
      },
      { method: 'GET', match: /\/dealerships\/dealership-1\/locations$/, handler: () => ({ items: [] }) },
    ])
    renderWithProviders(<UsersListPage />, { route: '/administration/business/users' })
    await screen.findByText('Anna Keller')
    await waitFor(() => {
      const pages = backend.callsTo(/\/dealerships\/dealership-1\/users$/).filter((c) => c.params.get('limit') === '100')
      expect(pages.map((c) => c.params.get('cursor'))).toEqual([null, 'page-2'])
    })
  })

  it('sorts server-side from the URL and the column header', async () => {
    const user = userEvent.setup()
    const backend = installFakeBackend(routes())
    renderWithProviders(<UsersListPage />, { route: '/administration/business/users?sort=lastLoginAt:desc' })
    await screen.findByText('Anna Keller')
    // The list's request (50 a page), not the colleagues' (100), which goes first: the list waits for its schema (KAN-461 PR-4b).
    expect(listCalls(backend)[0].params.get('sort')).toBe('lastLoginAt:desc')

    await user.click(screen.getByRole('columnheader', { name: /Name/ }))
    await waitFor(() => {
      const calls = backend.callsTo(/\/dealerships\/dealership-1\/users$/)
      expect(calls[calls.length - 1].params.get('sort')).toBe('lastName:asc')
    })
  })

  it('KAN-1127: applying a saved view puts its sort into the URL and the request, over the sort the URL held', async () => {
    seedSavedView('administration.users.list', {
      id: 'v1',
      name: 'Nach Nachname',
      snapshot: { sort: [{ field: 'lastName', direction: 'desc' }], filters: [] },
    })
    const backend = installFakeBackend(routes())
    renderWithProviders(
      <>
        <SavedViewUrlProbe />
        <UsersListPage />
      </>,
      { route: '/administration/business/users?sort=lastLoginAt:desc' },
    )
    await screen.findByText('Anna Keller')

    // KAN-1207: an own view is a tab on the toolbar line.
    await userEvent.setup().click(await screen.findByRole('button', { name: /^Nach Nachname/ }))
    await expectViewInUrl('lastName:desc', [])
    // … and into the grid preference (its local mirror), the fallback when a URL carries no sort.
    await waitFor(() => {
      const stored = JSON.parse(window.localStorage.getItem(mirrorKey('dms.preferences.grid.administration.users.list')) ?? '{}')
      expect(JSON.stringify(stored)).toContain('"field":"lastName","direction":"desc"')
    })
    await waitFor(() => {
      const calls = backend.callsTo(/\/dealerships\/dealership-1\/users$/)
      expect(calls[calls.length - 1].params.get('sort')).toBe('lastName:desc')
    })
  })

  it('resends an invitation from the row menu with an Idempotency-Key', async () => {
    const user = userEvent.setup()
    const backend = installFakeBackend([
      ...routes(),
      { method: 'POST', match: /\/users\/u-2\/invitations$/, handler: () => status(202) },
    ])
    renderWithProviders(<UsersListPage />, { route: '/administration/business/users' })
    await screen.findByText('Beat Frei')

    await user.click(screen.getAllByRole('button', { name: 'Zeilenaktionen' })[1])
    await user.click(await screen.findByText('Einladung erneut senden'))
    await waitFor(() => expect(backend.callsTo(/\/users\/u-2\/invitations$/, 'POST')).toHaveLength(1))
    expect(backend.callsTo(/\/users\/u-2\/invitations$/, 'POST')[0].headers.get('Idempotency-Key')).toBeTruthy()
  })

  it('filters by status through the URL and the search box', async () => {
    const user = userEvent.setup()
    const backend = installFakeBackend(routes())
    renderWithProviders(<UsersListPage />, { route: '/administration/business/users?status=invited' })
    await screen.findByText('Anna Keller')
    expect(listCalls(backend)[0].params.get('status')).toBe('invited')

    await user.type(screen.getByPlaceholderText('Name oder E-Mail …'), 'kel')
    await waitFor(() => {
      const calls = backend.callsTo(/\/dealerships\/dealership-1\/users$/)
      expect(calls[calls.length - 1].params.get('q')).toBe('kel')
    })
  })

  it('tells a non-manager that the screen is the manager’s instead of an empty grid', async () => {
    installFakeBackend([
      { method: 'GET', match: /\/dealerships\/dealership-1\/users$/, handler: () => status(403, { error: { code: 'forbidden', message: 'no', details: null } }) },
    ])
    renderWithProviders(<UsersListPage />, { route: '/administration/business/users' })
    expect(await screen.findByText('Nur für Betriebs-Admins')).toBeInTheDocument()
    for (const button of screen.getAllByRole('button', { name: 'Benutzer einladen' })) expect(button).toBeDisabled()
  })
})

// KAN-413 (ADR-060) — every stored user field is a column: the user's own
// correspondence language and signature block (KAN-201) too, hidden by
// default, sortable on the server; no language set reads as the Betrieb's.
describe('UsersListPage — the user\'s own settings are columns (KAN-413)', () => {
  it('offers both in the column panel, hidden by default, and shows their values once on', async () => {
    const ui = userEvent.setup()
    const backend = installFakeBackend([
      {
        method: 'GET',
        match: /\/dealerships\/dealership-1\/users$/,
        handler: () => ({
          items: [user({ correspondenceLanguage: 'fr', signatureBlock: 'Anna Keller\nVerkaufsberaterin' }), USERS[1]],
          nextCursor: null,
        }),
      },
      ...routes().slice(1),
    ])
    renderWithProviders(<UsersListPage />, { route: '/administration/business/users' })
    await screen.findByText('Anna Keller')

    const language = i18n.t('usersAdmin.columns.correspondenceLanguage')
    const block = i18n.t('usersAdmin.columns.signatureBlock')
    expect(screen.queryByRole('columnheader', { name: new RegExp(language) })).toBeNull()
    expect(screen.queryByRole('columnheader', { name: new RegExp(block) })).toBeNull()

    await ui.click(screen.getByRole('button', { name: i18n.t('common.gridToolbar.view') }))
    await ui.click(screen.getByRole('checkbox', { name: new RegExp(`^${language}$`) }))
    await ui.click(screen.getByRole('checkbox', { name: new RegExp(`^${block}$`) }))

    const grid = within(screen.getByRole('table'))
    expect(grid.getByText(i18n.t('account.languages.fr'))).toBeInTheDocument()
    expect(grid.getByText(i18n.t('usersAdmin.correspondenceLanguageDefault'))).toBeInTheDocument()
    expect(grid.getByText('Anna Keller · Verkaufsberaterin')).toBeInTheDocument()

    // ADR-060: who created and last changed the row are columns too.
    expect(screen.getByRole('checkbox', { name: new RegExp(`^${i18n.t('usersAdmin.columns.createdBy')}$`) })).toBeInTheDocument()
    expect(screen.getByRole('checkbox', { name: new RegExp(`^${i18n.t('usersAdmin.columns.updatedBy')}$`) })).toBeInTheDocument()

    await ui.click(screen.getByRole('columnheader', { name: new RegExp(language) }))
    await waitFor(() => {
      const calls = backend.callsTo(/\/dealerships\/dealership-1\/users$/)
      expect(calls[calls.length - 1].params.get('sort')).toBe('correspondenceLanguage:asc')
    })
  })
})

// KAN-407 (ADR-060) — «Weitere Betriebe»: the sister Betriebe the user also
// works in, as the API names them for this reader; shown by default.
describe('UsersListPage — the «Weitere Betriebe» column (KAN-407)', () => {
  it('shows each user\'s other Betriebe by name, and a dash for none', async () => {
    installFakeBackend([
      {
        method: 'GET',
        match: /\/dealerships\/dealership-1\/users$/,
        handler: () => ({
          items: [user({ otherDealershipNames: ['Garage Süd AG', 'Garage West AG'] }), USERS[1]],
          nextCursor: null,
        }),
      },
      ...routes().slice(1),
    ])
    renderWithProviders(<UsersListPage />, { route: '/administration/business/users' })
    await screen.findByText('Anna Keller')

    expect(screen.getByRole('columnheader', { name: new RegExp(i18n.t('usersAdmin.columns.otherDealerships')) })).toBeInTheDocument()
    expect(within(screen.getByRole('table')).getByText('Garage Süd AG, Garage West AG')).toBeInTheDocument()
  })
})

// KAN-401 — the person's photo beside the name: fetched only for a row that
// has one, initials otherwise.
describe('UsersListPage — the photo in the name column (KAN-401)', () => {
  it('shows the photo of a user who has one and the initials of one who has none', async () => {
    const createObjectURL = vi.fn(() => 'blob:anna-photo')
    const original = URL.createObjectURL
    URL.createObjectURL = createObjectURL
    try {
      const backend = installFakeBackend([
        {
          method: 'GET',
          match: /\/dealerships\/dealership-1\/users$/,
          handler: () => ({ items: [user({ hasPhoto: true }), USERS[1]], nextCursor: null }),
        },
        {
          method: 'GET',
          match: /\/users\/[^/]+\/photo$/,
          handler: () => new Response(new Uint8Array([0xff, 0xd8, 0xff, 0xe0]), { headers: { 'content-type': 'image/jpeg' } }),
        },
        ...routes().slice(1),
      ])
      renderWithProviders(<UsersListPage />, { route: '/administration/business/users' })
      await screen.findByText('Anna Keller')

      expect(await screen.findByRole('img', { name: 'Anna Keller' })).toHaveAttribute('src', 'blob:anna-photo')
      const photoCalls = backend.callsTo(/\/photo$/, 'GET')
      expect(photoCalls).toHaveLength(1)
      expect(photoCalls[0].pathname).toBe(`/dealerships/dealership-1/users/${USERS[0].id}/photo`)
    } finally {
      URL.createObjectURL = original
    }
  })
})

// KAN-461 PR-4b (ADR-179, ADR-060): the Users grid takes its sortable headers, filter fields
// and the default visibility of its stored columns from the served schema
// (`GET /dealerships/{id}/users/grid-schema`), and sends each filter as one
// `filter=field:op[:value]`, beside the status chip and the search box.
describe('UsersListPage — the served schema is the column registry (KAN-461 PR-4b)', () => {
  // A sorted header carries its sort rank («Name1»): the label is what precedes it.
  const headerTexts = () => screen.getAllByRole('columnheader').map((h) => (h.textContent ?? '').replace(/\d+$/, '')).filter((text) => text !== '')

  it('reads the schema and shows the documented columns by default, as before', async () => {
    const backend = installFakeBackend(routes())
    renderWithProviders(<UsersListPage />, { route: '/administration/business/users' })
    await screen.findByText('Anna Keller')

    expect(backend.callsTo(/\/dealerships\/dealership-1\/users\/grid-schema$/, 'GET').length).toBeGreaterThan(0)
    expect(headerTexts()).toEqual(
      ['name', 'status', 'jobTitle', 'access', 'manager', 'otherDealerships', 'primaryLocation', 'lastLogin'].map((c) =>
        i18n.t(`usersAdmin.columns.${c}`),
      ),
    )
  })

  it('sorts every column on the server, the worked-out ones too (U-10)', async () => {
    const ui = userEvent.setup()
    // KAN-1707 (part): the list's own requests answer an empty page once a header has sorted it, so each of the
    // columns' clicks redraws no rows (on a busy machine the redraws took this test past the 30 s limit). What is
    // asserted is the request each header sends, which is unchanged.
    let sorted = false
    const backend = installFakeBackend([
      {
        method: 'GET',
        match: /\/dealerships\/dealership-1\/users$/,
        handler: (req) => {
          if (req.params.get('limit') === '50' && sorted) return { items: [], nextCursor: null }
          return { items: USERS, nextCursor: null }
        },
      },
      ...routes().slice(1),
    ])
    renderWithProviders(<UsersListPage />, { route: '/administration/business/users' })
    await screen.findByText('Anna Keller')

    // Every column on: «Ansicht» lists each one by its header (KAN-1207).
    await ui.click(screen.getByRole('button', { name: i18n.t('common.gridToolbar.view') }))
    for (const box of screen.getAllByRole('checkbox') as HTMLInputElement[]) {
      if (!box.checked && !box.disabled) await ui.click(box)
    }
    await ui.keyboard('{Escape}')

    const sent = new Set<string>()
    const headers = screen.getAllByRole('columnheader').filter((h) => (h.textContent ?? '').trim() !== '')
    sorted = true
    for (const header of headers) {
      expect(header, header.textContent ?? '').toHaveAttribute('aria-sort')
      const before = listCalls(backend).length
      await ui.click(header)
      await waitFor(() => expect(listCalls(backend).length).toBeGreaterThan(before))
      sent.add((listCalls(backend).at(-1)?.params.get('sort') ?? '').split(':')[0])
    }
    // Each header sorts its own field; «Vorname» is the Name column's second key, its own sort a saved view's.
    expect([...sent].sort()).toEqual(SCHEMA_FIELDS.filter((f) => f !== 'firstName').sort())
  })

  it('sends a filter from the URL beside the status chip, and drops one the schema does not offer', async () => {
    const backend = installFakeBackend(routes())
    const filters = [
      { id: 'a', fieldId: 'department', type: 'text', condition: 'equals', value: 'Werkstatt' },
      { id: 'b', fieldId: 'isDealerManager', type: 'boolean', condition: 'is', value: true },
      { id: 'c', fieldId: 'accessRoles', type: 'text', condition: 'contains', value: 'sales' },
    ]
    renderWithProviders(<UsersListPage />, {
      route: `/administration/business/users?status=active&filters=${encodeURIComponent(JSON.stringify(filters))}`,
    })
    await screen.findByText('Anna Keller')

    await waitFor(() => expect(listCalls(backend).at(-1)?.params.getAll('filter')).toEqual(['department:equals:Werkstatt', 'isDealerManager:is:true']))
    expect(listCalls(backend).at(-1)?.params.get('status')).toBe('active')
    // Nothing goes out before the schema has arrived: every list request carries the filters.
    expect(listCalls(backend).every((c) => c.params.getAll('filter').length === 2)).toBe(true)
  })

  it('says a failed schema read instead of an endless skeleton', async () => {
    installFakeBackend([
      { method: 'GET', match: /\/dealerships\/dealership-1\/users\/grid-schema$/, handler: () => status(500, { error: { code: 'internal', message: 'x', details: null } }) },
      ...routes(),
    ])
    renderWithProviders(<UsersListPage />, { route: '/administration/business/users' })
    expect(await screen.findByText(i18n.t('usersAdmin.loadError'), {}, { timeout: 5000 })).toBeInTheDocument()
  })

  it('says what each of a user’s roles may change, over the «Zugriff» cell (KAN-1640)', async () => {
    const user = userEvent.setup()
    installFakeBackend(routes())
    renderWithProviders(<UsersListPage />, { route: '/administration/business/users' })

    const cell = await screen.findByText('Verkauf +1')
    await user.hover(cell)
    const tip = await screen.findByRole('tooltip')
    expect(tip.textContent).toContain(`Verkauf: ${i18n.t('usersAdmin.accessRoleSummary.sales')}`)
    expect(tip.textContent).toContain(`Lager: ${i18n.t('usersAdmin.accessRoleSummary.inventory')}`)
  })
})
