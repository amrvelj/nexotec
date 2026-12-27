// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useLocation } from 'react-router-dom'
import i18n from '../../../../i18n'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { installFakeBackend, type FakeBackend } from '../../../../test/fakeBackend'
import { DataExportPage } from '../../pages/DataExportPage'

// KAN-1207 (UIR-04, ADR-377): Verwaltung › Erweitert › Datenexport on the toolbar line — «Alle» and the user's own views, «Filter»
// on every column, «Ansicht» and refresh; no search, as the list never had one (ADR-418). Read whole, it sorts and
// filters in the browser (ADR-158, ADR-338), each in the URL under the grid's own key.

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
const EXPORTS = /^\/dealerships\/dealership-1\/exports$/

const exportRow = (id: string, status: string, createdAt: string, byteSize: number | null) => ({
  id, dealershipId: 'dealership-1', kind: 'self_service', status, requestedBy: 'user-1', reason: null, createdAt,
  producedAt: status === 'requested' ? null : createdAt, byteSize, downloadExpiresAt: status === 'ready' ? '2026-12-30T08:00:00Z' : null,
  acknowledgedAt: null, acknowledgedBy: null, expiredAt: null, failureReason: null, version: 1,
})
const ROWS = [
  exportRow('e-1', 'ready', '2026-12-20T08:00:00Z', 2_400_000),
  exportRow('e-2', 'expired', '2026-11-02T08:00:00Z', 1_900_000),
  exportRow('e-3', 'failed', '2026-10-15T08:00:00Z', null),
]

function LocationProbe() {
  return <span data-testid="location">{useLocation().search}</span>
}

function serve(): FakeBackend {
  return installFakeBackend([{ method: 'GET', match: EXPORTS, handler: () => ({ items: ROWS, nextCursor: null }) }])
}

function render(route = '/administration/advanced/export') {
  return renderWithProviders(
    <>
      <DataExportPage />
      <LocationProbe />
    </>,
    { route },
  )
}
const statuses = (grid: HTMLElement) => within(grid).getAllByRole('row').slice(1).map((line) => line.textContent ?? '')

afterEach(() => {
  cleanup()
  window.localStorage.clear()
})

describe('Datenexport on the toolbar line (KAN-1207)', () => {
  it('«Alle» counts every export; «Filter», «Ansicht» and refresh on the line, no search', async () => {
    serve()
    render()
    await screen.findByText(t('dataExport.status.ready'))
    await waitFor(() => expect(all()).toHaveAttribute('aria-label', t('common.gridToolbar.viewWithCount', { label: t('dataExport.views.all'), shown: '3' })))
    expect(all()).toHaveAttribute('aria-pressed', 'true')
    expect(document.querySelector('[data-grid-toolbar] input')).toBeNull()
    expect(screen.getByRole('button', { name: t('common.gridToolbar.filter') })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: t('common.gridToolbar.view') })).toBeInTheDocument()
  })

  it('a link\'s «Status ist Bereit» narrows in the browser, without reading again; «Alle» keeps counting', async () => {
    const backend = serve()
    const filters = JSON.stringify([{ id: 'p', fieldId: 'status', type: 'select', condition: 'is', value: 'ready' }])
    render(`/administration/advanced/export?dataExportsFilters=${encodeURIComponent(filters)}`)
    await screen.findByText(t('dataExport.status.ready'))
    expect(screen.queryByText(t('dataExport.status.expired'))).toBeNull()
    expect(backend.callsTo(EXPORTS, 'GET')).toHaveLength(1)
    expect(all()).toHaveAttribute('aria-label', expect.stringMatching(/3/))
    expect(screen.getByRole('button', { name: t('common.gridToolbar.filterWithCount', { count: 1 }) })).toBeInTheDocument()
  })

  it('a heading sorts in the browser, the sort in the URL under the grid\'s key', async () => {
    const user = userEvent.setup()
    serve()
    render()
    await screen.findByText(t('dataExport.status.ready'))
    const grid = screen.getByRole('table')
    await user.click(within(grid).getByRole('columnheader', { name: t('dataExport.columns.size') }))
    await waitFor(() => expect(statuses(grid)[0]).toContain(t('dataExport.status.failed')))
    await waitFor(() => expect(screen.getByTestId('location')).toHaveTextContent('dataExportsSort=byteSize%3Aasc'))
  })

  it('the filtered-empty state clears the filters', async () => {
    const user = userEvent.setup()
    serve()
    const filters = JSON.stringify([{ id: 'p', fieldId: 'status', type: 'select', condition: 'is', value: 'requested' }])
    render(`/administration/advanced/export?dataExportsFilters=${encodeURIComponent(filters)}`)
    await user.click(await screen.findByRole('button', { name: t('dataExport.emptyFiltered.action') }))
    expect(await screen.findByText(t('dataExport.status.ready'))).toBeInTheDocument()
    await waitFor(() => expect(screen.getByTestId('location')).not.toHaveTextContent('dataExportsFilters='))
  })

  it('reads every page: the newest export, on the second page, shows and «Alle» counts both', async () => {
    const backend = installFakeBackend([
      {
        method: 'GET',
        match: EXPORTS,
        handler: (req) =>
          req.params.get('cursor') === 'c-2'
            ? { items: [exportRow('e-9', 'requested', '2026-12-25T08:00:00Z', null)], nextCursor: null }
            : { items: ROWS, nextCursor: 'c-2' },
      },
    ])
    render()
    expect(await screen.findByText(t('dataExport.status.requested'))).toBeInTheDocument()
    await waitFor(() => expect(all()).toHaveAttribute('aria-label', expect.stringMatching(/4/)))
    expect(backend.callsTo(EXPORTS, 'GET').map((c) => c.params.get('cursor'))).toEqual([null, 'c-2'])
  })

  it('refresh reads the exports again', async () => {
    const user = userEvent.setup()
    const backend = serve()
    render()
    await screen.findByText(t('dataExport.status.ready'))
    const before = backend.callsTo(EXPORTS, 'GET').length
    await user.click(screen.getByRole('button', { name: t('common.refresh') }))
    await waitFor(() => expect(backend.callsTo(EXPORTS, 'GET').length).toBeGreaterThan(before))
  })
})
