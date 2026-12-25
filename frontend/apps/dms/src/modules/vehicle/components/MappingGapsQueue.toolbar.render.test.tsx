// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useLocation } from 'react-router-dom'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend, type FakeBackend, type FakeRoute } from '../../../test/fakeBackend'
import type { MappingGapRead } from '../../../api/types'
import { CatalogueBrowsePage } from '../pages/CatalogueBrowsePage'

// KAN-1207 (UIR-04, ADR-377): Katalog › Zuordnungslücken on the toolbar line — «Alle» and the user's own views, the
// search (`gapsq`), «Filter» on every column, «Ansicht» and refresh. The endpoint is paged and sorts nothing, so the
// queue sorts and filters in the browser over every page (ADR-430): while one is set, the remaining pages load.

// jsdom has no layout: every row is drawn — or, where a test sets `virtualWindow.rows`, only that many, as a short
// screen would, so the grid does not ask for the next page by itself (it asks within 10 rows of the end).
const virtualWindow = vi.hoisted(() => ({ rows: Number.POSITIVE_INFINITY }))
vi.mock('@tanstack/react-virtual', () => ({
  useVirtualizer: ({ count, estimateSize }: { count: number; estimateSize: () => number }) => {
    const size = estimateSize()
    return {
      getVirtualItems: () =>
        Array.from({ length: Math.min(count, virtualWindow.rows) }, (_, index) => ({ index, key: index, start: index * size, size })),
      getTotalSize: () => count * size,
      measure: () => {},
    }
  },
}))

const t = (key: string, options?: Record<string, unknown>) => i18n.t(key, options)
const all = () => document.querySelector<HTMLElement>('[data-view-tab="all"]')!
const GAPS = /\/vehicle-mdm\/mapping-gaps$/
const gap = (id: string, providerCode: string, occurrences: number, lastSeenAt: string): MappingGapRead =>
  ({
    id, provider: 'auto_i_dat', vehicleKind: 'car', codeGroup: 'fuel_type', providerCode, occurrences,
    firstSeenAt: '2026-01-02T12:00:00Z', lastSeenAt, resolved: false, resolvedAt: null, resolvedValueCode: null,
  }) as MappingGapRead
// Two pages: the second only reached by scrolling, or by a search, filter or sort (ADR-430). The first holds twelve,
// so with one row drawn the grid does not ask for more by itself; «A0» (sorting first) and «C3» are on the second.
const FIRST = [gap('g-1', 'B2', 40, '2026-11-02T12:00:00Z'), ...Array.from({ length: 11 }, (_, i) => gap(`g-1${i}`, `D${i + 10}`, 3, '2026-10-01T12:00:00Z'))]
const SECOND = [gap('g-3', 'C3', 900, '2026-12-01T12:00:00Z'), gap('g-4', 'A0', 1, '2026-09-01T12:00:00Z')]

function LocationProbe() {
  return <span data-testid="location">{useLocation().search}</span>
}

function serve(): FakeBackend {
  const me: FakeRoute = {
    method: 'GET',
    match: /\/auth\/me$/,
    handler: () => ({
      user: { id: 'u-1', dealershipId: 'dealership-1', firstName: 'Pia', lastName: 'Plattform', email: 'pia@example.ch', phone: null, role: 'admin', accessRoles: ['platform_admin'], isDealerManager: false, employmentStatus: 'active', authIdentityId: 'local:u-1', status: 'active', version: 1, createdAt: '2026-01-01T00:00:00Z', updatedAt: '2026-01-01T00:00:00Z', createdBy: null, updatedBy: null },
      activeDealership: { id: 'dealership-1', legalName: 'Garage Nord AG', dealerGroupId: 'g-1' },
      memberships: [{ id: 'dealership-1', legalName: 'Garage Nord AG' }],
      entitlements: ['sales'],
    }),
  }
  return installFakeBackend([
    me,
    {
      method: 'GET',
      match: GAPS,
      handler: (req) => (req.params.get('cursor') === 'c-2' ? { items: SECOND, nextCursor: null } : { items: FIRST, nextCursor: 'c-2' }),
    },
    { method: 'GET', match: /\/catalogue\/variants$/, handler: () => ({ items: [], nextCursor: null, total: 0, totalIsEstimate: false }) },
    { method: 'GET', match: /\/catalogue\/facets$/, handler: () => ({ facets: [] }) },
    { method: 'GET', match: /\/catalogue\/model-groups$/, handler: () => ({ items: [] }) },
  ])
}

function renderTab(route = '/catalogue?tab=mapping-gaps') {
  return renderWithProviders(
    <>
      <CatalogueBrowsePage />
      <LocationProbe />
    </>,
    { route },
  )
}
const codes = (grid: HTMLElement) =>
  within(grid)
    .getAllByRole('row')
    .slice(1)
    .map((line) => within(line).getAllByRole('cell')[3].textContent)
const secondPageReads = (backend: FakeBackend) => backend.callsTo(GAPS, 'GET').filter((c) => c.params.get('cursor') === 'c-2').length

afterEach(() => {
  cleanup()
  window.localStorage.clear()
  virtualWindow.rows = Number.POSITIVE_INFINITY
})

describe('Katalog › Zuordnungslücken on the toolbar line (KAN-1207)', () => {
  it('«Alle» and the search on the line', async () => {
    serve()
    renderTab()
    await screen.findByText('B2')
    expect(all()).toHaveAttribute('aria-pressed', 'true')
    expect(all()).toHaveTextContent(t('mappingGaps.views.all'))
    expect(document.querySelector('[data-grid-toolbar] input')).toHaveAttribute('placeholder', t('mappingGaps.searchPlaceholder'))
  })

  it('a filter from a link loads the remaining pages and narrows them all; «Alle» then counts every gap', async () => {
    const backend = serve()
    const filters = JSON.stringify([{ id: 'p', fieldId: 'occurrences', type: 'number', condition: 'atLeast', value: 100 }])
    renderTab(`/catalogue?tab=mapping-gaps&gapsFilters=${encodeURIComponent(filters)}`)
    // «C3» is only on the second page.
    expect(await screen.findByText('C3')).toBeInTheDocument()
    const grid = screen.getByRole('table')
    expect(within(grid).queryByText('B2')).toBeNull()
    expect(secondPageReads(backend)).toBe(1)
    await waitFor(() => expect(all()).toHaveAttribute('aria-label', t('common.gridToolbar.viewWithCount', { label: t('mappingGaps.views.all'), shown: '14' })))
  })

  it('a heading sorts over every page in the browser, the sort in the URL under its own key', async () => {
    const user = userEvent.setup()
    virtualWindow.rows = 1
    const backend = serve()
    renderTab()
    await screen.findByText('B2')
    expect(secondPageReads(backend)).toBe(0)
    const grid = screen.getByRole('table')
    await user.click(within(grid).getByRole('columnheader', { name: t('mappingGaps.columns.providerCode') }))
    // «A0» is on the second page: the sort read it before ordering.
    await waitFor(() => expect(codes(grid)).toEqual(['A0']))
    expect(secondPageReads(backend)).toBe(1)
    await waitFor(() => expect(screen.getByTestId('location')).toHaveTextContent('gapsSort=providerCode%3Aasc'))
  })

  it('the search finds a gap on a page not yet loaded, case ignored', async () => {
    const user = userEvent.setup()
    virtualWindow.rows = 1
    const backend = serve()
    renderTab()
    await screen.findByText('B2')
    expect(secondPageReads(backend)).toBe(0)
    await user.type(document.querySelector<HTMLInputElement>('[data-grid-toolbar] input')!, 'c3')
    expect(await screen.findByText('C3')).toBeInTheDocument()
    await waitFor(() => expect(screen.queryByText('B2')).toBeNull())
    expect(secondPageReads(backend)).toBe(1)
    await waitFor(() => expect(screen.getByTestId('location')).toHaveTextContent('gapsq=c3'))
  })

  it('the filtered-empty state clears the search and the filters', async () => {
    const user = userEvent.setup()
    serve()
    const filters = JSON.stringify([{ id: 'p', fieldId: 'providerCode', type: 'text', condition: 'equals', value: 'ZZ' }])
    renderTab(`/catalogue?tab=mapping-gaps&gapsq=b2&gapsFilters=${encodeURIComponent(filters)}`)
    await user.click(await screen.findByRole('button', { name: t('mappingGaps.emptyFilteredState.action') }))
    // «C3» matches neither the search nor the filter: both are gone.
    expect(await screen.findByText('C3')).toBeInTheDocument()
    expect(screen.getByText('B2')).toBeInTheDocument()
    expect(document.querySelector<HTMLInputElement>('[data-grid-toolbar] input')).toHaveValue('')
    await waitFor(() => expect(screen.getByTestId('location')).not.toHaveTextContent('gapsFilters='))
    await waitFor(() => expect(screen.getByTestId('location')).not.toHaveTextContent('gapsq='))
    expect(all()).toHaveAttribute('aria-pressed', 'true')
  })
})
