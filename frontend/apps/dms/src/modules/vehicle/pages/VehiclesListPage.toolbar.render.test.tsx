// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend, type FakeBackend } from '../../../test/fakeBackend'
import { seedSavedView } from '../../../test/savedViewUrl'
import type { VehicleListItem } from '../../../api/types'
import { VehiclesListPage } from './VehiclesListPage'

// KAN-1207 (UIR-04, ADR-377): the vehicle register on the toolbar line — one standard tab «Alle» counting
// the whole register by a one-row read (no search, no filter, no sort), the user's own views after it, every
// schema field filtering from «Filter» and its heading.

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
const SEARCH = /^\/vehicle-mdm\/search$/
const GRID_KEY = 'mdm.vehicles.list'
const REGISTER_TOTAL = 1284

const car = (id: string, vehicleNumber: string, make: string): VehicleListItem =>
  ({
    id, vehicleNumber, vin: `WVWZZZ1KZAW00000${id.slice(-1)}`, make, model: 'Golf', variant: null, plate: null,
    identifierKind: 'vin', vehicleStatus: 'active', mileage: 48500, firstRegistrationDate: '2021-03-01', stammnummer: null,
    typeApprovalNumber: null, catalogueMatchStatus: 'matched', catalogueVariantId: null, mergedIntoVehicleId: null,
    createdAt: '2026-01-01T00:00:00Z', updatedAt: '2026-01-01T00:00:00Z', version: 1,
  }) as unknown as VehicleListItem
const CARS = [car('v1', 'F-000001', 'Volkswagen'), car('v2', 'F-000002', 'Audi')]

/** The register answers a one-row read with its whole count; the grid's read with the rows a filter leaves. */
function serve(): FakeBackend {
  return installFakeBackend([
    {
      method: 'GET',
      match: SEARCH,
      handler: (req) => {
        if (req.params.get('limit') === '1') {
          return { resolved: null, pickerCandidates: [], filtered: { items: CARS.slice(0, 1), nextCursor: 'c', total: REGISTER_TOTAL, totalIsEstimate: false } }
        }
        const rows = req.params.getAll('filter').length > 0 ? CARS.filter((c) => c.make === 'Audi') : CARS
        return { resolved: null, pickerCandidates: [], filtered: { items: rows, nextCursor: null, total: rows.length, totalIsEstimate: false } }
      },
    },
  ])
}
const countReads = (backend: FakeBackend) => backend.callsTo(SEARCH, 'GET').filter((c) => c.params.get('limit') === '1')

afterEach(() => window.localStorage.clear())

describe('the vehicle register on the toolbar line (KAN-1207)', () => {
  it('one standard tab «Alle» counting the whole register, current while no filter is set; the old controls are gone', async () => {
    const backend = serve()
    renderWithProviders(<VehiclesListPage />, { route: '/vehicles?q=Golf&sort=vin:asc' })
    await screen.findByText('F-000001')

    await waitFor(() => expect(all().getAttribute('aria-label')).toMatch(/1.?284/))
    expect(all()).toHaveAttribute('aria-pressed', 'true')
    // The count is the register's: no search, no filter, no sort.
    const reads = countReads(backend)
    expect(reads.length).toBeGreaterThan(0)
    expect(reads.every((c) => c.params.get('q') === '' && c.params.getAll('filter').length === 0 && c.params.get('sort') === null)).toBe(true)
    expect(screen.queryByRole('button', { name: new RegExp(t('common.columnPanel.trigger')) })).toBeNull()
    expect(document.querySelector('[data-views-trigger-label]')).toBeNull()
    expect(screen.getByRole('button', { name: t('common.gridToolbar.view') })).toBeInTheDocument()
  })

  it('a filter from a heading is sent to the grid, not the count; «Alle» is no longer current and clears it', async () => {
    const user = userEvent.setup()
    const backend = serve()
    renderWithProviders(<VehiclesListPage />, { route: '/vehicles' })
    await screen.findByText('F-000002')
    await waitFor(() => expect(all().getAttribute('aria-label')).toMatch(/1.?284/))

    await user.click(screen.getByRole('button', { name: t('common.gridFilter.headingOpen', { column: t('vehiclesList.columns.make') }) }))
    const dialog = await screen.findByRole('dialog')
    await user.type(within(dialog).getByRole('textbox'), 'Audi')
    await waitFor(() => expect(screen.queryByText('F-000001')).toBeNull())
    expect(all().getAttribute('aria-label')).toMatch(/1.?284/)
    expect(countReads(backend).every((c) => c.params.getAll('filter').length === 0)).toBe(true)
    await waitFor(() => expect(all()).toHaveAttribute('aria-pressed', 'false'))
    expect(await screen.findByRole('button', { name: t('common.gridToolbar.filterWithCount', { count: 1 }) })).toBeInTheDocument()
    await user.keyboard('{Escape}')

    await user.click(all())
    await waitFor(() => expect(all()).toHaveAttribute('aria-pressed', 'true'))
    expect(await screen.findByText('F-000001')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: t('common.gridToolbar.filter') })).toBeInTheDocument()
  })

  it('a view saved from the line is a tab, current at once; an own view without filters clears those set', async () => {
    const user = userEvent.setup()
    serve()
    seedSavedView(GRID_KEY, { id: 'v-plain', name: 'Nach VIN', snapshot: { sort: [{ field: 'vin', direction: 'asc' }] } })
    renderWithProviders(<VehiclesListPage />, {
      route: `/vehicles?filters=${encodeURIComponent(JSON.stringify([{ id: 'a', fieldId: 'make', type: 'text', condition: 'contains', value: 'Audi' }]))}`,
    })
    await screen.findByText('F-000002')

    await user.click(screen.getByRole('button', { name: /^Nach VIN/ }))
    await waitFor(() => expect(screen.getByRole('button', { name: t('common.gridToolbar.filter') })).toBeInTheDocument())
    expect(await screen.findByText('F-000001')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: t('common.viewsAndFilters.confirmSaveView') }))
    await user.type(await screen.findByRole('textbox', { name: t('common.viewsAndFilters.savePlaceholder') }), 'Meine Fahrzeuge{Enter}')
    const tab = await screen.findByRole('button', { name: /^Meine Fahrzeuge/ })
    await waitFor(() => expect(tab).toHaveAttribute('aria-pressed', 'true'))
    expect(all()).toHaveAttribute('aria-pressed', 'false')
  })

  it('refresh reads the «Alle» count again with the rows', async () => {
    const user = userEvent.setup()
    const backend = serve()
    renderWithProviders(<VehiclesListPage />, { route: '/vehicles' })
    await screen.findByText('F-000001')
    await waitFor(() => expect(countReads(backend).length).toBeGreaterThan(0))
    const before = countReads(backend).length

    await user.click(screen.getByRole('button', { name: t('common.refresh') }))
    await waitFor(() => expect(countReads(backend).length).toBeGreaterThan(before))
  })

  it('an own view whose filter the grid does not offer is no tab\'s (ADR-102)', async () => {
    seedSavedView(GRID_KEY, {
      id: 'v-1', name: 'Alt', snapshot: { filters: [{ id: 'p', fieldId: 'kontrollschild', type: 'text', condition: 'equals', value: 'x' }] },
    })
    const user = userEvent.setup()
    serve()
    renderWithProviders(<VehiclesListPage />, { route: '/vehicles' })
    await screen.findByText('F-000001')

    await user.click(screen.getByRole('button', { name: /^Alt/ }))
    await waitFor(() =>
      expect(Array.from(document.querySelectorAll('[data-view-tab]')).filter((el) => el.getAttribute('aria-pressed') === 'true')).toEqual([]),
    )
  })
})
