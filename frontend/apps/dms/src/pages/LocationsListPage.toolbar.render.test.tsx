// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { renderWithProviders } from '../test/renderWithProviders'
import { installFakeBackend, type FakeBackend } from '../test/fakeBackend'
import { seedSavedView } from '../test/savedViewUrl'
import { location } from '../test/fixtures'
import { LocationsListPage } from './LocationsListPage'
import i18n from '../i18n'

// KAN-1207 (UIR-04, ADR-377): Verwaltung › Standorte on the toolbar line — one standard tab «Alle» with the
// Standorte the Betrieb has, the user's own views after it, every column filtering in the browser (ADR-338)
// from «Filter» and its heading, «Ansicht» (row height and the columns, which the page header's «Spalten»
// button held) and refresh. No search box (ADR-418): the list never searched.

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
const heading = (text: string) => screen.queryAllByRole('columnheader').find((h) => h.textContent?.trim() === text) ?? null
const LOCATIONS = /^\/dealerships\/[^/]+\/locations$/

function serve(): FakeBackend {
  return installFakeBackend([
    {
      method: 'GET',
      match: LOCATIONS,
      handler: () => ({
        items: [
          location({ id: 'loc-a', name: 'Aarau', email: 'aarau@example.ch', isActive: true }),
          location({ id: 'loc-b', name: 'Bern', isActive: false }),
        ],
      }),
    },
    { method: 'GET', match: /^\/holiday-calendars$/, handler: () => ({ items: [] }) },
  ])
}

afterEach(() => window.localStorage.clear())

describe('Standorte on the toolbar line (KAN-1207)', () => {
  it('one tab «Alle» with the Standorte the Betrieb has, current; no search box; the old «Spalten» button is gone', async () => {
    serve()
    renderWithProviders(<LocationsListPage />, { route: '/administration/business/locations' })
    await screen.findByText('Aarau')

    await waitFor(() => expect(all()).toHaveAttribute('aria-label', t('common.gridToolbar.viewWithCount', { label: t('locations.views.all'), shown: '2' })))
    expect(all()).toHaveAttribute('aria-pressed', 'true')
    expect(screen.queryByRole('textbox')).toBeNull()
    expect(screen.queryByRole('button', { name: new RegExp(t('common.columnPanel.trigger')) })).toBeNull()
    expect(screen.getByRole('button', { name: t('common.gridToolbar.view') })).toBeInTheDocument()
  })

  it('the «Status» heading filters in the browser and the URL keeps it; «Alle» still counts every Standort and clears it', async () => {
    const user = userEvent.setup()
    serve()
    renderWithProviders(<LocationsListPage />, { route: '/administration/business/locations' })
    await screen.findByText('Bern')

    await user.click(screen.getByRole('button', { name: t('common.gridFilter.headingOpen', { column: t('locations.columns.status') }) }))
    const dialog = await screen.findByRole('dialog')
    await user.click(within(dialog).getByLabelText(t('locations.status.active')))
    await waitFor(() => expect(screen.queryByText('Bern')).toBeNull())
    expect(screen.getByText('Aarau')).toBeInTheDocument()
    expect(all()).toHaveAttribute('aria-label', t('common.gridToolbar.viewWithCount', { label: t('locations.views.all'), shown: '2' }))
    await waitFor(() => expect(all()).toHaveAttribute('aria-pressed', 'false'))
    expect(await screen.findByRole('button', { name: t('common.gridToolbar.filterWithCount', { count: 1 }) })).toBeInTheDocument()
    await user.keyboard('{Escape}')

    await user.click(all())
    expect(await screen.findByText('Bern')).toBeInTheDocument()
    expect(all()).toHaveAttribute('aria-pressed', 'true')
  })

  it('a link\'s filter is applied; an own view whose filter the list does not offer is no tab\'s (ADR-102)', async () => {
    seedSavedView('administration.locations.list', {
      id: 'v-1', name: 'Alt', snapshot: { filters: [{ id: 'p', fieldId: 'retired', type: 'text', condition: 'equals', value: 'x' }] },
    })
    const user = userEvent.setup()
    serve()
    const filters = JSON.stringify([{ id: 'p', fieldId: 'name', type: 'text', condition: 'contains', value: 'Aar' }])
    renderWithProviders(<LocationsListPage />, { route: `/administration/business/locations?filters=${encodeURIComponent(filters)}` })
    await screen.findByText('Aarau')
    expect(screen.queryByText('Bern')).toBeNull()

    await user.click(screen.getByRole('button', { name: /^Alt/ }))
    await waitFor(() =>
      expect(Array.from(document.querySelectorAll('[data-view-tab]')).filter((el) => el.getAttribute('aria-pressed') === 'true')).toEqual([]),
    )
  })

  it('«Ansicht» shows a hidden column', async () => {
    const user = userEvent.setup()
    serve()
    renderWithProviders(<LocationsListPage />, { route: '/administration/business/locations' })
    await screen.findByText('Aarau')
    const email = t('locations.columns.email')
    expect(heading(email)).toBeNull()

    await user.click(screen.getByRole('button', { name: t('common.gridToolbar.view') }))
    await user.click(screen.getByRole('checkbox', { name: new RegExp(`^${email}$`) }))
    await waitFor(() => expect(heading(email)).not.toBeNull())
    expect(screen.getByText('aarau@example.ch')).toBeInTheDocument()
  })

  it('refresh reads the Standorte and their holiday calendars again', async () => {
    const user = userEvent.setup()
    const backend = serve()
    renderWithProviders(<LocationsListPage />, { route: '/administration/business/locations' })
    await screen.findByText('Aarau')
    const reads = () => backend.callsTo(LOCATIONS, 'GET').length
    const calendarReads = () => backend.callsTo(/^\/holiday-calendars$/, 'GET').length
    const before = [reads(), calendarReads()]

    await user.click(screen.getByRole('button', { name: t('common.refresh') }))
    await waitFor(() => expect(reads()).toBeGreaterThan(before[0]))
    await waitFor(() => expect(calendarReads()).toBeGreaterThan(before[1]))
  })
})
