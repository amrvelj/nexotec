// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Route, Routes, useLocation } from 'react-router-dom'
import { renderWithProviders } from '../../../test/renderWithProviders'
import i18n from '../../../i18n'
import { ALL_ENTITLEMENTS, ALL_GATED_CAPABILITIES, installFakeBackend, status, type FakeBackend } from '../../../test/fakeBackend'
import { TranslationsPage } from './TranslationsPage'

// KAN-1207 (UIR-04, ADR-377): the missing-key log on the toolbar line, below the UI strings on the same tab — «Alle»
// with the reports read and the user's own views, «Filter» on every column (in the browser, ADR-338), «Ansicht» and
// refresh; no search box, as the endpoint does not search (ADR-418). Its filters are its own URL key,
// `missingFilters`, beside the UI strings' `filters` (ADR-056).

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
const MISSING = /^\/platform\/ui-translations\/missing$/
const REPORTS = [
  { key: 'kan209.gone', language: 'fr', reportCount: 3, firstReportedAt: '2026-10-30T08:00:00Z', lastReportedAt: '2026-10-31T09:00:00Z' },
  { key: 'kan209.often', language: 'de', reportCount: 1234, firstReportedAt: '2026-10-29T08:00:00Z', lastReportedAt: '2026-10-30T09:00:00Z' },
  { key: 'kan209.rare', language: 'it', reportCount: 1, firstReportedAt: '2026-10-28T08:00:00Z', lastReportedAt: '2026-10-28T09:00:00Z' },
]

function LocationProbe() {
  return <span data-testid="location">{useLocation().search}</span>
}

function serve(answer: () => unknown = () => ({ items: REPORTS })): FakeBackend {
  return installFakeBackend([
    {
      method: 'GET',
      match: /\/auth\/me$/,
      handler: () => ({
        user: { id: 'u-1', firstName: 'Pia', lastName: 'Plattform', email: 'pia@nexotec.ch', accessRoles: ['platform_admin'], isDealerManager: false },
        activeDealership: { id: 'dealership-1', legalName: 'Test Motors AG' },
        memberships: [{ id: 'dealership-1', legalName: 'Test Motors AG' }],
        entitlements: ALL_ENTITLEMENTS,
        writableCapabilities: ALL_GATED_CAPABILITIES,
      }),
    },
    { method: 'GET', match: /^\/platform\/ui-translations$/, handler: () => ({ items: [], nextCursor: null, total: 0, totalIsEstimate: false }) },
    { method: 'GET', match: /^\/platform\/ui-translations\/namespaces$/, handler: () => ({ items: [] }) },
    { method: 'GET', match: MISSING, handler: answer },
  ])
}

function renderPage(route = '/platform/content/translations') {
  return renderWithProviders(
    <Routes>
      <Route path="/platform/content/translations" element={<><TranslationsPage /><LocationProbe /></>} />
    </Routes>,
    { route },
  )
}
const log = () => screen.findByRole('table', { name: t('translations.missing.gridLabel') })
// The tab holds two toolbar lines: the keys' first, the log's second.
const logLine = () => document.querySelectorAll<HTMLElement>('[data-grid-toolbar]')[1]

afterEach(() => {
  cleanup()
  window.localStorage.clear()
})

describe('Gemeldete fehlende Schlüssel on the toolbar line (KAN-1207)', () => {
  it('«Alle» with the reports, current; no search box on its line; the old «Spalten» is gone', async () => {
    serve()
    renderPage()
    await within(await log()).findByText('kan209.gone')

    const all = () => logLine().querySelector('[data-view-tab="all"]')!
    await waitFor(() => expect(all()).toHaveAttribute('aria-label', t('common.gridToolbar.viewWithCount', { label: t('translations.missing.views.all'), shown: '3' })))
    expect(all()).toHaveAttribute('aria-pressed', 'true')
    expect(logLine().querySelector('input')).toBeNull()
    expect(screen.queryByRole('button', { name: 'Spalten' })).toBeNull()
  })

  it('the «Sprache» heading filters in the browser, under its own URL key, the keys\' filters untouched', async () => {
    const user = userEvent.setup()
    const backend = serve()
    renderPage()
    const grid = await log()
    await within(grid).findByText('kan209.gone')
    const reads = backend.callsTo(MISSING, 'GET').length

    await user.click(within(grid).getByRole('button', { name: t('common.gridFilter.headingOpen', { column: t('translations.missing.columns.language') }) }))
    const dialog = await screen.findByRole('dialog')
    await user.click(within(dialog).getByLabelText(t('translations.languages.fr')))
    await waitFor(() => expect(within(grid).queryByText('kan209.often')).toBeNull())
    expect(within(grid).getByText('kan209.gone')).toBeInTheDocument()
    expect(backend.callsTo(MISSING, 'GET').length).toBe(reads)
    await waitFor(() => expect(screen.getByTestId('location')).toHaveTextContent('missingFilters='))
    expect(new URLSearchParams(screen.getByTestId('location').textContent ?? '').get('filters')).toBeNull()
  })

  it('a count filter keeps the reports at least that often', async () => {
    serve()
    const filters = JSON.stringify([{ id: 'p', fieldId: 'count', type: 'number', condition: 'atLeast', value: 3 }])
    renderPage(`/platform/content/translations?missingFilters=${encodeURIComponent(filters)}`)
    const grid = await log()
    expect(await within(grid).findByText('kan209.often')).toBeInTheDocument()
    expect(within(grid).getByText('kan209.gone')).toBeInTheDocument()
    expect(within(grid).queryByText('kan209.rare')).toBeNull()
  })

  it('a failed read keeps its line and refresh and says so once, never that nothing was reported', async () => {
    const user = userEvent.setup()
    let fail = true
    const backend = serve(() => (fail ? status(403, { code: 'forbidden', message: 'x' }) : { items: REPORTS }))
    renderPage()
    const grid = await log()
    // The refusal's own words (apiRefusalText) on the grid's error line, with its retry.
    expect(await screen.findByRole('button', { name: t('common.retry') })).toBeInTheDocument()
    expect(logLine().querySelector('[data-view-tab="all"]')).not.toBeNull()
    expect(screen.queryByText(t('translations.missing.empty'))).toBeNull()

    fail = false
    const before = backend.callsTo(MISSING, 'GET').length
    await user.click(within(logLine()).getByRole('button', { name: t('common.refresh') }))
    await waitFor(() => expect(backend.callsTo(MISSING, 'GET').length).toBeGreaterThan(before))
    expect(await within(grid).findByText('kan209.gone')).toBeInTheDocument()
  })

  it('refresh on its line reads the log again', async () => {
    const user = userEvent.setup()
    const backend = serve()
    renderPage()
    await within(await log()).findByText('kan209.gone')
    const before = backend.callsTo(MISSING, 'GET').length

    await user.click(within(logLine()).getByRole('button', { name: t('common.refresh') }))
    await waitFor(() => expect(backend.callsTo(MISSING, 'GET').length).toBeGreaterThan(before))
  })
})
