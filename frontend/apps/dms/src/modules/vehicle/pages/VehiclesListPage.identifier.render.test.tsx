// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, screen, within } from '@testing-library/react'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend } from '../../../test/fakeBackend'
import type { VehicleListItem, VehicleSearchResult } from '../../../api/types'
import { VehiclesListPage } from './VehiclesListPage'

// KAN-82 — an identifier hit no longer carries a page of its own (it was an
// unrelated one, and global search showed it). FR-V-06 still says the hit
// "resolves above the grid … which stays where it was", so the screen
// reads the unfiltered list for the grid itself. An identifier that
// matches nothing says so instead of showing the whole fleet.

// jsdom has no layout; render every row (same shim as the paging test).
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

function makeVehicle(n: number): VehicleListItem {
  return {
    id: `veh-${n}`, vehicleNumber: `F-00000${n}`, vin: `VIN0000000000000${n}`, stammnummer: null,
    typeApprovalNumber: null, firstRegistrationDate: null, catalogueVariantId: null,
    catalogueMatchStatus: 'unverified', vehicleStatus: 'active', identifierKind: 'vin', mergedIntoVehicleId: null, version: 1,
    createdAt: '2026-01-01T00:00:00Z', updatedAt: '2026-01-01T00:00:00Z',
  }
}

const FLEET = [makeVehicle(1), makeVehicle(2), makeVehicle(3)]
const EMPTY_PAGE = { items: [], nextCursor: null, total: 0, totalIsEstimate: false }

const SEARCH: Record<string, VehicleSearchResult> = {
  '': { resolved: null, pickerCandidates: [], filtered: { items: FLEET, nextCursor: null, total: 3, totalIsEstimate: false } },
  'ZH 12345': { resolved: { ...FLEET[1], currentPlate: 'ZH 12345' }, pickerCandidates: [], filtered: EMPTY_PAGE },
  'AG 55555': { resolved: null, pickerCandidates: [], filtered: EMPTY_PAGE },
  'BE 77777': {
    resolved: null,
    pickerCandidates: [
      { id: FLEET[0].id, vehicleNumber: FLEET[0].vehicleNumber, vin: FLEET[0].vin, plate: 'BE 77777', plateGroupId: 'pg-77777', isConflict: false, make: null, model: null },
      { id: FLEET[2].id, vehicleNumber: FLEET[2].vehicleNumber, vin: FLEET[2].vin, plate: 'BE 77777', plateGroupId: 'pg-77777', isConflict: false, make: null, model: null },
    ],
    filtered: EMPTY_PAGE,
  },
}

function renderAt(route: string) {
  const backend = installFakeBackend([
    { match: /^\/vehicle-mdm\/search$/, handler: (req) => SEARCH[req.params.get('q') ?? ''] },
  ])
  renderWithProviders(<VehiclesListPage />, { route })
  return backend
}

const tr = (key: string) => i18n.t(key)

afterEach(() => cleanup())

describe('VehiclesListPage — an identifier resolves above a grid that stays where it was (KAN-82)', () => {
  it('a resolved plate shows the match above the unfiltered list, in the chosen sort', async () => {
    const backend = renderAt('/vehicles?q=ZH%2012345&sort=vin:asc')

    const alert = await screen.findByRole('alert')
    expect(within(alert).getByText(tr('vehiclesList.resolved.title'))).toBeInTheDocument()
    expect(within(alert).getByText('F-000002')).toBeInTheDocument()

    // The grid below is the whole list — the matched car included, so its
    // VIN shows twice: once in the match, once in its grid row.
    expect(await screen.findByText(FLEET[0].vin)).toBeInTheDocument()
    expect(screen.getByText(FLEET[2].vin)).toBeInTheDocument()
    expect(screen.getAllByText(FLEET[1].vin)).toHaveLength(2)
    expect(screen.queryByText(tr('vehiclesList.emptyFilteredState.title'))).not.toBeInTheDocument()
    // The «Alle» tab's count is a one-row read of all the group's cars (KAN-1207), not the grid's.
    const calls = backend.callsTo(/^\/vehicle-mdm\/search$/, 'GET').filter((c) => c.params.get('limit') !== '1')
    expect(calls.map((c) => c.params.get('q'))).toEqual(expect.arrayContaining(['ZH 12345', '']))
    // The grid under the hit is the user's grid: it keeps their sort.
    expect(calls.filter((c) => c.params.get('q') === '').every((c) => c.params.get('sort') === 'vin:asc')).toBe(true)
  })

  it('an identifier that matches nothing shows the no-match state, not the fleet', async () => {
    renderAt('/vehicles?q=AG%2055555')

    expect(await screen.findByText(tr('vehiclesList.emptyFilteredState.title'))).toBeInTheDocument()
    for (const v of FLEET) expect(screen.queryByText(v.vin)).not.toBeInTheDocument()
    expect(screen.queryByText(tr('vehiclesList.resolved.title'))).not.toBeInTheDocument()
  })
})

describe('VehiclesListPage — a Wechselschild is informational, never a warning (ADR-114, KAN-547)', () => {
  it('shows the two cars of one plate in a blue picker titled as a Wechselschild', async () => {
    renderAt('/vehicles?q=BE%2077777')

    const picker = await screen.findByTestId('plate-picker-wechselschild')
    expect(picker).toHaveTextContent(tr('vehiclesList.picker.wechselschildTitle'))
    expect(screen.queryByTestId('plate-picker-conflict')).not.toBeInTheDocument()
  })
})

// KAN-947 (step 4) — the status and the catalogue match are the kit's pills, as everywhere else,
// never the square upper-case Mantine badge.
describe('Vehicles list — the status column is the kit pill (KAN-947)', () => {
  it('renders «Aktiv» as a kit badge, not a Mantine one', async () => {
    renderAt('/vehicles')
    const statuses = await screen.findAllByText(i18n.t('vehiclesList.status.active'))
    expect(statuses).toHaveLength(FLEET.length)
    for (const status of statuses) expect(status.closest('.mantine-Badge-root')).toBeNull()
  })
})
