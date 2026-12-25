// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useLocation } from 'react-router-dom'
import i18n from '../../../../i18n'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { installFakeBackend, type FakeBackend, type FakeRoute } from '../../../../test/fakeBackend'
import type { BrandRead } from '../../../../api/types'
import { CatalogueBrowsePage } from '../../pages/CatalogueBrowsePage'

// KAN-1207 (UIR-04, ADR-377): Katalog › Marken on the toolbar line — «Alle» with every brand and the user's own views,
// the search (`brandsQ`), «Filter» on every column, «Ansicht» and refresh; the list is read whole, so it sorts and
// filters in the browser (ADR-158, ADR-338), each under its own URL key beside the other tabs'.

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
const BRANDS_LIST = /\/vehicle-mdm\/brands$/
const brand = (id: string, code: string, displayName: string, updatedAt: string): BrandRead =>
  ({ id, code, displayName, version: 1, createdAt: '2026-01-01T08:00:00Z', updatedAt }) as BrandRead
const BRANDS = [
  brand('b-vw', 'vw', 'Volkswagen', '2026-11-02T08:00:00Z'),
  brand('b-audi', 'audi', 'Audi', '2026-10-01T08:00:00Z'),
  brand('b-skoda', 'skoda', 'Škoda', '2026-12-01T08:00:00Z'),
]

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
    { method: 'GET', match: BRANDS_LIST, handler: () => ({ items: BRANDS, nextCursor: null }) },
    { method: 'GET', match: /\/catalogue\/variants$/, handler: () => ({ items: [], nextCursor: null, total: 0, totalIsEstimate: false }) },
    { method: 'GET', match: /\/catalogue\/facets$/, handler: () => ({ facets: [] }) },
    { method: 'GET', match: /\/catalogue\/model-groups$/, handler: () => ({ items: [] }) },
  ])
}

function renderTab(route = '/catalogue?tab=brands') {
  return renderWithProviders(
    <>
      <CatalogueBrowsePage />
      <LocationProbe />
    </>,
    { route },
  )
}
const names = (grid: HTMLElement) =>
  within(grid)
    .getAllByRole('row')
    .slice(1)
    .map((line) => within(line).getAllByRole('cell')[0].textContent)

afterEach(() => {
  cleanup()
  window.localStorage.clear()
})

describe('Katalog › Marken on the toolbar line (KAN-1207)', () => {
  it('«Alle» with every brand, current; the search on the line', async () => {
    serve()
    renderTab()
    await screen.findByText('Volkswagen')

    await waitFor(() => expect(all()).toHaveAttribute('aria-label', t('common.gridToolbar.viewWithCount', { label: t('brandsAdmin.views.all'), shown: '3' })))
    expect(all()).toHaveAttribute('aria-pressed', 'true')
    expect(document.querySelector('[data-grid-toolbar] input')).toHaveAttribute('placeholder', t('brandsAdmin.searchPlaceholder'))
    expect(screen.getByRole('button', { name: t('brandsAdmin.create') })).toBeInTheDocument()
  })

  it('a heading sorts the brands in the browser, the sort in the URL under its own key', async () => {
    const user = userEvent.setup()
    serve()
    renderTab()
    await screen.findByText('Volkswagen')
    const grid = screen.getByRole('table')
    expect(names(grid)).toEqual(['Volkswagen', 'Audi', 'Škoda'])

    await user.click(within(grid).getByRole('columnheader', { name: t('brandsAdmin.columns.displayName') }))
    // «Škoda» beside «S»: the text order of every language (ADR-190).
    await waitFor(() => expect(names(grid)).toEqual(['Audi', 'Škoda', 'Volkswagen']))
    await waitFor(() => expect(screen.getByTestId('location')).toHaveTextContent('brandsSort=displayName%3Aasc'))
  })

  it('the «Geändert» heading filters in the browser, without asking the API again; «Alle» keeps counting', async () => {
    const user = userEvent.setup()
    const backend = serve()
    renderTab()
    await screen.findByText('Volkswagen')
    const grid = screen.getByRole('table')
    const reads = backend.callsTo(BRANDS_LIST, 'GET').length

    await user.click(within(grid).getByRole('button', { name: t('common.gridFilter.headingOpen', { column: t('brandsAdmin.columns.updatedAt') }) }))
    const dialog = await screen.findByRole('dialog')
    const from = within(dialog).getAllByRole('textbox')[0]
    await user.type(from, '01.11.2026')
    await waitFor(() => expect(within(grid).queryByText('Audi')).toBeNull())
    expect(within(grid).getByText('Volkswagen')).toBeInTheDocument()
    expect(within(grid).getByText('Škoda')).toBeInTheDocument()
    expect(backend.callsTo(BRANDS_LIST, 'GET').length).toBe(reads)
    expect(all()).toHaveAttribute('aria-label', t('common.gridToolbar.viewWithCount', { label: t('brandsAdmin.views.all'), shown: '3' }))
    await waitFor(() => expect(screen.getByTestId('location')).toHaveTextContent('brandsFilters='))
  })

  it('the filtered-empty state clears the search and the filters', async () => {
    const user = userEvent.setup()
    serve()
    const filters = JSON.stringify([{ id: 'p', fieldId: 'code', type: 'text', condition: 'equals', value: 'audi' }])
    renderTab(`/catalogue?tab=brands&brandsQ=volks&brandsFilters=${encodeURIComponent(filters)}`)
    await user.click(await screen.findByRole('button', { name: t('brandsAdmin.emptyFilteredState.action') }))
    expect(await screen.findByText('Volkswagen')).toBeInTheDocument()
    expect(screen.getByText('Audi')).toBeInTheDocument()
    await waitFor(() => expect(screen.getByTestId('location')).not.toHaveTextContent('brandsFilters='))
  })

  it('refresh reads the brands again', async () => {
    const user = userEvent.setup()
    const backend = serve()
    renderTab()
    await screen.findByText('Volkswagen')
    const before = backend.callsTo(BRANDS_LIST, 'GET').length

    await user.click(screen.getByRole('button', { name: t('common.refresh') }))
    await waitFor(() => expect(backend.callsTo(BRANDS_LIST, 'GET').length).toBeGreaterThan(before))
  })
})
