// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../../i18n'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { installFakeBackend, type FakeBackend } from '../../../../test/fakeBackend'
import { seedSavedView } from '../../../../test/savedViewUrl'
import gridSchemas from '../../../../api/gridSchemas.json'
import { SupportSessionLogGrid } from './SupportSessionLogGrid'

// KAN-1207 (UIR-04, ADR-377): the support-session log on the toolbar line — one standard tab «Alle»
// counting the whole log by a one-row read (never the filters), the user's own views after it, every field
// filtering from «Filter» and its heading (the log's column ids predate the schema's field names), «Ansicht»
// with the row height and the columns, and no search box: the log's endpoint does not search.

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
const all = () => document.querySelector<HTMLElement>('[data-view-tab="all"]')!
const PATH = '/dealerships/d-1/support-sessions'
const LOG = /^\/dealerships\/d-1\/support-sessions$/
const GRID_KEY = 'supportSessionLog.test'

const entry = (id: string, staffName: string) => ({
  id, staffUserId: `s-${id}`, targetUserId: 'user-2', dealershipId: 'd-1', reason: 'Ticket 4712', startedAt: '2026-11-20T09:00:00Z',
  expiresAt: '2026-11-20T10:00:00Z', endedAt: '2026-11-20T09:20:00Z', endedBy: 'user', active: false, staffName,
  targetUserName: 'Beat Verkauf', dealershipName: 'Garage Nord AG',
})
const ENTRIES = [entry('ss-1', 'Petra Support'), entry('ss-2', 'Marco Hilfe')]

function serve(): FakeBackend {
  return installFakeBackend([
    { method: 'GET', match: /^\/dealerships\/d-1\/support-sessions\/grid-schema$/, handler: () => gridSchemas['/v1/dealerships/{dealership_id}/support-sessions'] },
    {
      method: 'GET',
      match: LOG,
      handler: (req) => {
        if (req.params.get('limit') === '1') return { items: ENTRIES.slice(0, 1), nextCursor: 'c', total: 42, totalIsEstimate: false }
        const rows = req.params.getAll('filter').some((f) => f.startsWith('staffName:')) ? ENTRIES.slice(1) : ENTRIES
        return { items: rows, nextCursor: null, total: rows.length, totalIsEstimate: false }
      },
    },
  ])
}
const countReads = (backend: FakeBackend) => backend.callsTo(LOG, 'GET').filter((c) => c.params.get('limit') === '1')
const logReads = (backend: FakeBackend) => backend.callsTo(LOG, 'GET').filter((c) => c.params.get('limit') !== '1')
const renderLog = (route = '/administration/advanced/support-sessions') =>
  renderWithProviders(<SupportSessionLogGrid gridKey={GRID_KEY} path={PATH} />, { route })

afterEach(() => window.localStorage.clear())

describe('the support-session log on the toolbar line (KAN-1207)', () => {
  it('one tab «Alle» counting the whole log, never the filters; «Ansicht» and no search box; the old control is gone', async () => {
    const backend = serve()
    const filters = JSON.stringify([{ id: 'p', fieldId: 'state', type: 'select', condition: 'is', value: 'running' }])
    renderLog(`/administration/advanced/support-sessions?sessionFilters=${encodeURIComponent(filters)}`)
    await screen.findByText('Petra Support')

    await waitFor(() =>
      expect(all()).toHaveAttribute('aria-label', t('common.gridToolbar.viewWithCount', { label: t('supportSessions.log.views.all'), shown: '42' })),
    )
    expect(countReads(backend).every((c) => c.params.getAll('filter').length === 0)).toBe(true)
    // A filter from the link is set: «Alle» is not current, and «Filter» counts it.
    expect(all()).toHaveAttribute('aria-pressed', 'false')
    expect(screen.getByRole('button', { name: t('common.gridToolbar.filterWithCount', { count: 1 }) })).toBeInTheDocument()
    expect(screen.queryByRole('textbox')).toBeNull()
    expect(document.querySelector('[data-views-trigger-label]')).toBeNull()

    await userEvent.setup().click(screen.getByRole('button', { name: t('common.gridToolbar.view') }))
    expect(await screen.findByRole('checkbox', { name: new RegExp(`^${t('supportSessions.log.columns.reason')}$`) })).toBeInTheDocument()
  })

  it('the «Nexotec-Support» heading (column staff, field staffName) filters its field; «Alle» clears it', async () => {
    const user = userEvent.setup()
    const backend = serve()
    renderLog()
    await screen.findByText('Petra Support')
    expect(all()).toHaveAttribute('aria-pressed', 'true')

    await user.click(screen.getByRole('button', { name: t('common.gridFilter.headingOpen', { column: t('supportSessions.log.columns.staff') }) }))
    const dialog = await screen.findByRole('dialog')
    await user.type(within(dialog).getByRole('textbox'), 'Marco')
    await waitFor(() => expect(logReads(backend).at(-1)?.params.getAll('filter').some((f) => f.startsWith('staffName:'))).toBe(true))
    await waitFor(() => expect(screen.queryByText('Petra Support')).toBeNull())
    await waitFor(() => expect(all()).toHaveAttribute('aria-pressed', 'false'))
    await user.keyboard('{Escape}')

    await user.click(all())
    await waitFor(() => expect(logReads(backend).at(-1)?.params.getAll('filter')).toEqual([]))
    expect(all()).toHaveAttribute('aria-pressed', 'true')
  })

  it('an own view is a tab; one whose filter the log does not offer is no tab\'s (ADR-102)', async () => {
    seedSavedView(GRID_KEY, {
      id: 'v-1', name: 'Alt', snapshot: { filters: [{ id: 'p', fieldId: 'retired', type: 'text', condition: 'equals', value: 'x' }] },
    })
    const user = userEvent.setup()
    serve()
    renderLog()
    await screen.findByText('Petra Support')

    await user.click(screen.getByRole('button', { name: /^Alt/ }))
    await waitFor(() =>
      expect(Array.from(document.querySelectorAll('[data-view-tab]')).filter((el) => el.getAttribute('aria-pressed') === 'true')).toEqual([]),
    )
  })

  it('one staff member\'s log (the platform\'s staff page) counts that member\'s sessions: the path\'s own query stays', async () => {
    const backend = installFakeBackend([
      { method: 'GET', match: /^\/platform\/support-sessions\/grid-schema$/, handler: () => gridSchemas['/v1/platform/support-sessions'] },
      { method: 'GET', match: /^\/platform\/support-sessions$/, handler: () => ({ items: ENTRIES, nextCursor: null, total: 2, totalIsEstimate: false }) },
    ])
    renderWithProviders(<SupportSessionLogGrid gridKey={GRID_KEY} path="/platform/support-sessions?staffUserId=s-1" showDealership />, {
      route: '/platform/users',
    })
    await screen.findByText('Petra Support')

    const reads = () => backend.callsTo(/^\/platform\/support-sessions$/, 'GET')
    await waitFor(() => expect(reads().some((c) => c.params.get('limit') === '1')).toBe(true))
    expect(reads().every((c) => c.params.get('staffUserId') === 's-1')).toBe(true)
  })

  it('refresh reads the log and the «Alle» count again', async () => {
    const user = userEvent.setup()
    const backend = serve()
    renderLog()
    await screen.findByText('Petra Support')
    await waitFor(() => expect(countReads(backend).length).toBe(1))
    const before = logReads(backend).length

    await user.click(screen.getByRole('button', { name: t('common.refresh') }))
    await waitFor(() => expect(countReads(backend).length).toBe(2))
    expect(logReads(backend).length).toBeGreaterThan(before)
  })
})
