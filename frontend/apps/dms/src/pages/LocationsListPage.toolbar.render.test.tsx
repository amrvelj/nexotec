// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { renderWithProviders } from '../test/renderWithProviders'
import { installFakeBackend, type FakeBackend } from '../test/fakeBackend'
import { location } from '../test/fixtures'
import { LocationsListPage } from './LocationsListPage'
import i18n from '../i18n'

// KAN-1207 (UIR-04, ADR-377): Verwaltung › Standorte on the toolbar line. The list has no views, no filters
// and no search (ADR-418), so the line holds «Ansicht» — the row height and the columns, which the page
// header's «Spalten» button held — and refresh; no tabs, no search box.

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

const t = (key: string) => i18n.t(key)
const heading = (text: string) => screen.queryAllByRole('columnheader').find((h) => h.textContent?.trim() === text) ?? null
const LOCATIONS = /^\/dealerships\/[^/]+\/locations$/

function serve(): FakeBackend {
  return installFakeBackend([
    { method: 'GET', match: LOCATIONS, handler: () => ({ items: [location({ id: 'loc-a', name: 'Aarau', email: 'aarau@example.ch' })] }) },
    { method: 'GET', match: /^\/holiday-calendars$/, handler: () => ({ items: [] }) },
  ])
}

afterEach(() => window.localStorage.clear())

describe('Standorte on the toolbar line (KAN-1207)', () => {
  it('no tabs and no search box; the old «Spalten» button is gone', async () => {
    serve()
    renderWithProviders(<LocationsListPage />, { route: '/administration/locations' })
    await screen.findByText('Aarau')

    expect(document.querySelector('[data-grid-toolbar]')).not.toBeNull()
    expect(document.querySelectorAll('[data-view-tab]')).toHaveLength(0)
    expect(screen.queryByRole('textbox')).toBeNull()
    expect(screen.queryByRole('button', { name: new RegExp(t('common.columnPanel.trigger')) })).toBeNull()
    expect(screen.getByRole('button', { name: t('common.gridToolbar.view') })).toBeInTheDocument()
  })

  it('«Ansicht» shows a hidden column', async () => {
    const user = userEvent.setup()
    serve()
    renderWithProviders(<LocationsListPage />, { route: '/administration/locations' })
    await screen.findByText('Aarau')
    const email = t('locations.columns.email')
    expect(heading(email)).toBeNull()

    await user.click(screen.getByRole('button', { name: t('common.gridToolbar.view') }))
    await user.click(screen.getByRole('checkbox', { name: new RegExp(`^${email}$`) }))
    await waitFor(() => expect(heading(email)).not.toBeNull())
    expect(screen.getByText('aarau@example.ch')).toBeInTheDocument()
  })

  it('refresh reads the Standorte again', async () => {
    const user = userEvent.setup()
    const backend = serve()
    renderWithProviders(<LocationsListPage />, { route: '/administration/locations' })
    await screen.findByText('Aarau')
    const reads = () => backend.callsTo(LOCATIONS, 'GET').length
    const before = reads()

    await user.click(screen.getByRole('button', { name: t('common.refresh') }))
    await waitFor(() => expect(reads()).toBeGreaterThan(before))
  })
})
