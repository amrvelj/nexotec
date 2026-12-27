// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useLocation } from 'react-router-dom'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend, type FakeBackend } from '../../../test/fakeBackend'
import gridSchemas from '../../../api/gridSchemas.json'
import { PlatformUsersPage } from './PlatformUsersPage'

// KAN-1207 (UIR-04, ADR-377): the platform's staff list on the toolbar line — «Alle» and the user's own views,
// «Filter» on every column, «Ansicht», refresh; no toolbar search (the endpoint does not search). The list is read
// whole and sorts and filters in the browser (ADR-158, ADR-338). The support-session log below keeps its own keys.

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
const STAFF = /\/platform\/staff$/
const LOG = /\/platform\/support-sessions$/

const holder = (id: string, firstName: string, lastName: string, over: Record<string, unknown> = {}) => ({
  id, firstName, lastName, email: `${firstName.toLowerCase()}@nexotec.example`, status: 'active', version: 1,
  homeDealershipId: 'platform', homeDealershipName: 'Nexotec', inPlatformTenant: true, mfaEnrolled: true, runningSupportSessionId: null, ...over,
})
const ROWS = [
  holder('s-1', 'Anna', 'Keller', { runningSupportSessionId: 'ss-1' }),
  holder('s-2', 'Beat', 'Frei', { mfaEnrolled: false, inPlatformTenant: false, homeDealershipId: 'd-1', homeDealershipName: 'Garage Nord AG' }),
  holder('s-3', 'Chiara', 'Rossi', { status: 'invited' }),
]

function LocationProbe() {
  return <span data-testid="location">{useLocation().search}</span>
}

function serve(): FakeBackend {
  return installFakeBackend([
    { method: 'GET', match: STAFF, handler: () => ({ items: ROWS, nextCursor: null }) },
    { method: 'GET', match: /\/platform\/support-sessions\/grid-schema$/, handler: () => gridSchemas['/v1/platform/support-sessions'] },
    { method: 'GET', match: LOG, handler: () => ({ items: [], nextCursor: null, total: 0, totalIsEstimate: false }) },
  ])
}

function render(route = '/platform/users') {
  return renderWithProviders(
    <>
      <PlatformUsersPage />
      <LocationProbe />
    </>,
    { route },
  )
}
const staffGrid = () => screen.getByRole('table', { name: t('supportSessions.staff.ariaLabel') })
// The staff grid's toolbar is the page's first; the log's follows it.
const all = () => document.querySelectorAll<HTMLElement>('[data-view-tab="all"]')[0]
const names = (grid: HTMLElement) => within(grid).getAllByRole('row').slice(1).map((row) => row.textContent ?? '')

afterEach(() => {
  cleanup()
  window.localStorage.clear()
})

describe('Plattform-Benutzer on the toolbar line (KAN-1207)', () => {
  it('«Alle» counts every holder; «Filter», «Ansicht» and refresh on the line, no toolbar search', async () => {
    serve()
    render()
    await screen.findByText('Anna Keller')
    await waitFor(() => expect(all()).toHaveAttribute('aria-label', t('common.gridToolbar.viewWithCount', { label: t('supportSessions.staff.views.all'), shown: '3' })))
    const toolbar = all().closest('[data-grid-toolbar]') as HTMLElement
    expect(toolbar.querySelector('input')).toBeNull()
    expect(within(toolbar).getByRole('button', { name: t('common.gridToolbar.filter') })).toBeInTheDocument()
    expect(within(toolbar).getByRole('button', { name: t('common.gridToolbar.view') })).toBeInTheDocument()
  })

  it('a link\'s «Zweiter Faktor ist Fehlt» narrows in the browser, without reading again, and leaves the log alone', async () => {
    const backend = serve()
    const filters = JSON.stringify([{ id: 'p', fieldId: 'mfa', type: 'select', condition: 'is', value: 'no' }])
    render(`/platform/users?staffFilters=${encodeURIComponent(filters)}`)
    await within(await screen.findByRole('table', { name: t('supportSessions.staff.ariaLabel') })).findByText('Beat Frei')
    expect(within(staffGrid()).queryByText('Anna Keller')).toBeNull()
    expect(backend.callsTo(STAFF, 'GET')).toHaveLength(1)
    expect(all()).toHaveAttribute('aria-label', expect.stringMatching(/3/))
    // The log's read carries no filter: the staff list's filters are its own.
    await waitFor(() => expect(backend.callsTo(LOG, 'GET').length).toBeGreaterThan(0))
    expect(backend.callsTo(LOG, 'GET').every((call) => call.params.getAll('filter').length === 0)).toBe(true)
  })

  it('«Support-Sitzung» filters on a running session', async () => {
    serve()
    const filters = JSON.stringify([{ id: 'p', fieldId: 'session', type: 'select', condition: 'is', value: 'running' }])
    render(`/platform/users?staffFilters=${encodeURIComponent(filters)}`)
    expect(await screen.findByText('Anna Keller')).toBeInTheDocument()
    expect(within(staffGrid()).queryByText('Beat Frei')).toBeNull()
  })

  it('«Konto» filters on the Betrieb a legacy holder is still homed in', async () => {
    serve()
    const filters = JSON.stringify([{ id: 'p', fieldId: 'home', type: 'text', condition: 'contains', value: 'Nord' }])
    render(`/platform/users?staffFilters=${encodeURIComponent(filters)}`)
    expect(await screen.findByText('Beat Frei')).toBeInTheDocument()
    expect(within(staffGrid()).queryByText('Anna Keller')).toBeNull()
  })

  it('«Konto» with «Nexotec» finds the accounts in the platform tenant, as the cell reads', async () => {
    serve()
    const filters = JSON.stringify([{ id: 'p', fieldId: 'home', type: 'text', condition: 'contains', value: 'Nexotec' }])
    render(`/platform/users?staffFilters=${encodeURIComponent(filters)}`)
    expect(await screen.findByText('Anna Keller')).toBeInTheDocument()
    expect(within(staffGrid()).queryByText('Beat Frei')).toBeNull()
  })

  it('«Konto» sorts Nexotec\'s own accounts first, then the legacy holders by their Betrieb', async () => {
    installFakeBackend([
      {
        method: 'GET',
        match: STAFF,
        handler: () => ({
          items: [
            ...ROWS,
            holder('s-4', 'Zora', 'Alt', { inPlatformTenant: false, homeDealershipId: 'd-2', homeDealershipName: 'Autohaus Ost AG' }),
          ],
          nextCursor: null,
        }),
      },
      { method: 'GET', match: /\/platform\/support-sessions\/grid-schema$/, handler: () => gridSchemas['/v1/platform/support-sessions'] },
      { method: 'GET', match: LOG, handler: () => ({ items: [], nextCursor: null, total: 0, totalIsEstimate: false }) },
    ])
    render('/platform/users?platformStaffSort=home%3Aasc')
    await screen.findByText('Anna Keller')
    await waitFor(() => expect(names(staffGrid()).map((n) => n.split('@')[0])).toEqual([
      expect.stringContaining('Anna Keller'), expect.stringContaining('Chiara Rossi'), expect.stringContaining('Zora Alt'), expect.stringContaining('Beat Frei'),
    ]))
  })

  it('«Status» sorts by rank, so its editor says «Aufsteigend» / «Absteigend» (ADR-397)', async () => {
    const user = userEvent.setup()
    serve()
    render()
    await screen.findByText('Anna Keller')
    await user.click(within(staffGrid()).getByRole('button', { name: t('common.gridFilter.headingOpen', { column: t('supportSessions.staff.columns.status') }) }))
    expect(await screen.findByRole('button', { name: t('common.filterEditor.sortAscending.rank') })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: t('common.filterEditor.sortAscending.text') })).toBeNull()
  })

  it('«Status» sorts by the lifecycle, invited before active, the sort in the URL', async () => {
    const user = userEvent.setup()
    serve()
    render()
    await screen.findByText('Anna Keller')
    await user.click(within(staffGrid()).getByRole('columnheader', { name: t('supportSessions.staff.columns.status') }))
    await waitFor(() => expect(names(staffGrid())[0]).toContain('Chiara Rossi'))
    await waitFor(() => expect(screen.getByTestId('location')).toHaveTextContent('platformStaffSort=status%3Aasc'))
  })

  it('the filtered-empty state clears the filters', async () => {
    const user = userEvent.setup()
    serve()
    const filters = JSON.stringify([{ id: 'p', fieldId: 'status', type: 'select', condition: 'is', value: 'suspended' }])
    render(`/platform/users?staffFilters=${encodeURIComponent(filters)}`)
    await user.click(await screen.findByRole('button', { name: t('supportSessions.staff.emptyFiltered.action') }))
    expect(await screen.findByText('Anna Keller')).toBeInTheDocument()
    await waitFor(() => expect(screen.getByTestId('location')).not.toHaveTextContent('staffFilters='))
  })
})
