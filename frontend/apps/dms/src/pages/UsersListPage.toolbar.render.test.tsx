// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useLocation } from 'react-router-dom'
import i18n from '../i18n'
import { renderWithProviders } from '../test/renderWithProviders'
import { installFakeBackend, type FakeBackend } from '../test/fakeBackend'
import { seedSavedView } from '../test/savedViewUrl'
import { UsersListPage } from './UsersListPage'

// KAN-1207 (UIR-04, ADR-377): Verwaltung › Benutzer on the toolbar line — «Alle» and each status as tabs,
// one for one with the chips they replace, each counted by a one-row read of its status alone; the user's
// own views after them, each opening the tab it was saved on (ADR-416); every field filtering from its
// heading, though the users' column ids predate the schema's field names.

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

const t = (key: string, options?: Record<string, unknown>) => i18n.t(key, options)
const tab = (id: string) => document.querySelector<HTMLElement>(`[data-view-tab="${id}"]`)!
const LIST = /^\/dealerships\/dealership-1\/users$/
const GRID_KEY = 'administration.users.list'
/** Each status's count, as the server answers a one-row read of it. */
const COUNTS: Record<string, number> = { all: 12, invited: 2, active: 8, suspended: 1, deactivated: 1 }

const person = (id: string, firstName: string, lastName: string, status: string) => ({
  id, dealershipId: 'dealership-1', firstName, lastName, email: `${firstName.toLowerCase()}@example.ch`, phone: null, role: 'sales',
  accessRoles: ['sales'], isDealerManager: false, employmentStatus: 'active', authIdentityId: `local:${id}`, status, version: 1,
  createdAt: '2026-01-01T00:00:00Z', updatedAt: '2026-01-01T00:00:00Z', createdBy: null, updatedBy: null, directDial: null,
  employeeNumber: null, department: null, lineManagerUserId: null, salesAdvisorCode: null, commissionRelevant: false,
  validFrom: null, validTo: null, invitedAt: '2026-01-01T00:00:00Z', lastLoginAt: null, deactivatedAt: null, deactivationReason: null,
  hasSignatureImage: false, correspondenceLanguage: null, signatureBlock: null, invitationExpiresAt: null, primaryLocationId: null,
  additionalLocationIds: [],
})
const PEOPLE = [person('u-1', 'Anna', 'Keller', 'active'), person('u-2', 'Beat', 'Frei', 'invited')]

function serve(): FakeBackend {
  return installFakeBackend([
    {
      method: 'GET',
      match: LIST,
      handler: (req) => {
        const status = req.params.get('status')
        if (req.params.get('limit') === '1') {
          return { items: PEOPLE.slice(0, 1), nextCursor: 'c', total: COUNTS[status ?? 'all'], totalIsEstimate: false }
        }
        let rows = status ? PEOPLE.filter((p) => p.status === status) : PEOPLE
        if (req.params.getAll('filter').some((f) => f.startsWith('lastName:'))) rows = rows.filter((p) => p.lastName === 'Frei')
        return { items: rows, nextCursor: null, total: rows.length, totalIsEstimate: false }
      },
    },
    { method: 'GET', match: /^\/dealerships\/dealership-1\/locations$/, handler: () => ({ items: [] }) },
  ])
}
const listCalls = (backend: FakeBackend) => backend.callsTo(LIST, 'GET').filter((c) => c.params.get('limit') === '50')
const countReads = (backend: FakeBackend) => backend.callsTo(LIST, 'GET').filter((c) => c.params.get('limit') === '1')

function LocationProbe() {
  return <div data-testid="location-search">{useLocation().search}</div>
}

afterEach(() => window.localStorage.clear())

describe('the users list on the toolbar line (KAN-1207)', () => {
  it('«Alle» and each status are tabs with their own counts, read without the search or filters; the old controls are gone', async () => {
    const backend = serve()
    renderWithProviders(<UsersListPage />, { route: '/administration/business/users?q=Kel' })
    await screen.findByText('Anna Keller')

    for (const [id, count] of Object.entries(COUNTS)) {
      const label = id === 'all' ? t('usersAdmin.views.all') : t(`usersAdmin.status.${id}`)
      await waitFor(() => expect(tab(id)).toHaveAttribute('aria-label', t('common.gridToolbar.viewWithCount', { label, shown: String(count) })))
    }
    expect(tab('all')).toHaveAttribute('aria-pressed', 'true')
    expect(countReads(backend).every((c) => c.params.get('q') === null && c.params.getAll('filter').length === 0)).toBe(true)
    expect(screen.queryByRole('button', { name: new RegExp(t('common.columnPanel.trigger')) })).toBeNull()
    expect(document.querySelector('[data-views-trigger-label]')).toBeNull()
    expect(screen.getByRole('button', { name: t('common.gridToolbar.view') })).toBeInTheDocument()
  })

  it('a status tab reads that status and is kept in the URL; «Alle» clears it', async () => {
    const user = userEvent.setup()
    const backend = serve()
    renderWithProviders(
      <>
        <LocationProbe />
        <UsersListPage />
      </>,
      { route: '/administration/business/users' },
    )
    await screen.findByText('Anna Keller')

    await user.click(tab('invited'))
    await waitFor(() => expect(listCalls(backend).at(-1)?.params.get('status')).toBe('invited'))
    expect(screen.getByTestId('location-search').textContent).toContain('status=invited')
    await waitFor(() => expect(screen.queryByText('Anna Keller')).toBeNull())
    expect(tab('invited')).toHaveAttribute('aria-pressed', 'true')

    await user.click(tab('all'))
    await waitFor(() => expect(listCalls(backend).at(-1)?.params.get('status')).toBeNull())
    expect(screen.getByTestId('location-search').textContent).not.toContain('status=')
    expect(tab('all')).toHaveAttribute('aria-pressed', 'true')
  })

  it('the «Name» heading filters its schema field (lastName), sent and counted on «Filter»', async () => {
    const user = userEvent.setup()
    const backend = serve()
    renderWithProviders(<UsersListPage />, { route: '/administration/business/users' })
    await screen.findByText('Anna Keller')

    await user.click(screen.getByRole('button', { name: t('common.gridFilter.headingOpen', { column: t('usersAdmin.columns.name') }) }))
    const dialog = await screen.findByRole('dialog')
    await user.type(within(dialog).getByRole('textbox'), 'Frei')
    await waitFor(() => expect(listCalls(backend).at(-1)?.params.getAll('filter').some((f) => f.startsWith('lastName:'))).toBe(true))
    await waitFor(() => expect(screen.queryByText('Anna Keller')).toBeNull())
    expect(await screen.findByRole('button', { name: t('common.gridToolbar.filterWithCount', { count: 1 }) })).toBeInTheDocument()
  })

  it('a view saved on a status tab opens that tab again; one whose filter the grid does not offer is no tab\'s (ADR-102)', async () => {
    seedSavedView(GRID_KEY, { id: 'v-1', name: 'Alt', snapshot: { filters: [{ id: 'p', fieldId: 'retired', type: 'text', condition: 'equals', value: 'x' }] } })
    const user = userEvent.setup()
    const backend = serve()
    renderWithProviders(<UsersListPage />, { route: '/administration/business/users?status=invited' })
    await screen.findByText('Beat Frei')

    await user.click(screen.getByRole('button', { name: t('common.viewsAndFilters.confirmSaveView') }))
    await user.type(await screen.findByRole('textbox', { name: t('common.viewsAndFilters.savePlaceholder') }), 'Offene Einladungen{Enter}')
    const saved = await screen.findByRole('button', { name: /^Offene Einladungen/ })
    await waitFor(() => expect(saved).toHaveAttribute('aria-pressed', 'true'))

    await user.click(tab('all'))
    await waitFor(() => expect(listCalls(backend).at(-1)?.params.get('status')).toBeNull())
    await user.click(screen.getByRole('button', { name: /^Offene Einladungen/ }))
    await waitFor(() => expect(listCalls(backend).at(-1)?.params.get('status')).toBe('invited'))

    await user.click(screen.getByRole('button', { name: /^Alt/ }))
    await waitFor(() =>
      expect(Array.from(document.querySelectorAll('[data-view-tab]')).filter((el) => el.getAttribute('aria-pressed') === 'true')).toEqual([]),
    )
  })

  it('the «Funktion» heading (column jobTitle, field role) sorts by its field and hides its own column', async () => {
    const user = userEvent.setup()
    const backend = serve()
    renderWithProviders(<UsersListPage />, { route: '/administration/business/users' })
    await screen.findByText('Anna Keller')
    const jobTitle = t('usersAdmin.columns.jobTitle')

    const openEditor = async () => {
      await user.click(screen.getByRole('button', { name: t('common.gridFilter.headingOpen', { column: jobTitle }) }))
      return within(await screen.findByRole('dialog'))
    }
    const ascending = [t('common.filterEditor.sortAscending.text'), t('common.filterEditor.sortAscending.rank')]
    const editor = await openEditor()
    await user.click(editor.getAllByRole('button').find((b) => ascending.includes(b.textContent?.trim() ?? ''))!)
    await waitFor(() => expect(listCalls(backend).at(-1)?.params.get('sort')).toBe('role:asc'))

    await user.keyboard('{Escape}')
    await user.click((await openEditor()).getByRole('button', { name: t('common.filterEditor.hideColumn') }))
    await waitFor(() => expect(screen.queryByRole('columnheader', { name: new RegExp(jobTitle) })).toBeNull())
  })

  it('a status the list does not know is no tab: «Alle» is current and nothing is sent for it', async () => {
    const backend = serve()
    renderWithProviders(<UsersListPage />, { route: '/administration/business/users?status=retired' })
    await screen.findByText('Anna Keller')
    expect(tab('all')).toHaveAttribute('aria-pressed', 'true')
    expect(listCalls(backend).every((c) => c.params.get('status') === null)).toBe(true)
  })

  it('«Zurücksetzen» on no results shows every row, and the own view that led there is no longer current', async () => {
    seedSavedView(GRID_KEY, {
      id: 'v-none', name: 'Niemand', snapshot: { scope: 'suspended', filters: [] },
    })
    const user = userEvent.setup()
    const backend = serve()
    renderWithProviders(<UsersListPage />, { route: '/administration/business/users' })
    await screen.findByText('Anna Keller')

    await user.click(screen.getByRole('button', { name: /^Niemand/ }))
    await waitFor(() => expect(listCalls(backend).at(-1)?.params.get('status')).toBe('suspended'))
    await user.click(await screen.findByRole('button', { name: t('usersAdmin.emptyFilteredState.action') }))

    expect(await screen.findByText('Anna Keller')).toBeInTheDocument()
    await waitFor(() => expect(tab('all')).toHaveAttribute('aria-pressed', 'true'))
    expect(screen.getByRole('button', { name: /^Niemand/ })).toHaveAttribute('aria-pressed', 'false')
  })

  it('refresh reads the tabs\' counts again with the rows', async () => {
    const user = userEvent.setup()
    const backend = serve()
    renderWithProviders(<UsersListPage />, { route: '/administration/business/users' })
    await screen.findByText('Anna Keller')
    await waitFor(() => expect(countReads(backend).length).toBe(5))

    await user.click(screen.getByRole('button', { name: t('common.refresh') }))
    await waitFor(() => expect(countReads(backend).length).toBeGreaterThanOrEqual(10))
  })
})
