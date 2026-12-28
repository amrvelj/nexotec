// @vitest-environment jsdom
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from 'vitest'
import { useLocation } from 'react-router-dom'
import { act, cleanup, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { mirrorKey } from '../../../test/SignedIn'
import { installFakeBackend, type FakeBackend, type FakeRoute } from '../../../test/fakeBackend'
import gridSchemas from '../../../api/gridSchemas.json'
import type { GridSchemaRead, VehicleListItem, VehicleSearchResult } from '../../../api/types'
import { formatKilometres } from '../../../shared/format'
import { VehiclesListPage } from './VehiclesListPage'

// KAN-461 PR-3 (ADR-179, ADR-060): the Vehicles grid takes its columns,
// default visibility, sortable headers and filter fields from the served
// schema (`GET /vehicle-mdm/grid-schema`), and sends each filter as one
// `filter=field:op[:value]` to `/vehicle-mdm/search`. KAN-1168 (Anto,
// 2026-12-15): the Kontrollschild is one of them — a default column that sorts
// and filters like the others.

// jsdom has no layout: render every row (the shim the paging test uses).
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

const SCHEMA = (gridSchemas as Record<string, GridSchemaRead>)['/v1/vehicle-mdm/search']
const GRID_STORAGE_KEY = mirrorKey('dms.preferences.grid.mdm.vehicles.list')
const SEARCH = /^\/vehicle-mdm\/search$/
const tr = (key: string) => i18n.t(key)

const CAR: VehicleListItem = {
  id: 'veh-1', vehicleNumber: 'F-000001', vin: 'ZAR94000007123456', stammnummer: '123456789',
  typeApprovalNumber: '1AB234', firstRegistrationDate: '2019-04-01', catalogueVariantId: 'var-1',
  catalogueMatchStatus: 'matched', vehicleStatus: 'active', identifierKind: 'vin', mergedIntoVehicleId: null, version: 1,
  createdAt: '2026-01-01T10:00:00Z', updatedAt: '2026-02-01T10:00:00Z',
  plate: 'TI 245678', make: 'Alfa Romeo', model: 'Giulia', variant: '2.0 Veloce', mileage: 48500,
  ausstattungCodes: ['A1', 'B2'], extras: ['Anhängerkupplung', 'Standheizung'], eigenschaften: ['Nichtraucher'],
  providerAusstattung: { fr: 'Toit ouvrant', de: 'Schiebedach' },
}
const BARE: VehicleListItem = {
  id: 'veh-2', vehicleNumber: 'F-000002', vin: 'WVWZZZ1JZXW000002', stammnummer: null, typeApprovalNumber: null,
  firstRegistrationDate: null, catalogueVariantId: null, catalogueMatchStatus: 'unverified', vehicleStatus: 'active',
  identifierKind: 'chassis_number', mergedIntoVehicleId: null, version: 1,
  createdAt: '2026-01-01T10:00:00Z', updatedAt: '2026-01-01T10:00:00Z',
  plate: null, make: null, model: null, variant: null, mileage: null, ausstattungCodes: [], extras: [], eigenschaften: [],
  providerAusstattung: { it: 'Tetto apribile' },
}

function page(items: VehicleListItem[]): VehicleSearchResult {
  return { resolved: null, pickerCandidates: [], filtered: { items, nextCursor: null, total: items.length, totalIsEstimate: false } }
}

/** The grid's own reads: the «Alle» tab's count is a one-row read (KAN-1207). */
const listCalls = (backend: FakeBackend) => backend.callsTo(SEARCH, 'GET').filter((c) => c.params.get('limit') !== '1')

const searchRoute = (items: VehicleListItem[] = [CAR]): FakeRoute => ({ method: 'GET', match: SEARCH, handler: () => page(items) })

/** A stored layout that hides nothing: every column of the registry shows. */
function showEveryColumn() {
  window.localStorage.setItem(
    GRID_STORAGE_KEY,
    JSON.stringify({ schemaVersion: 1, sort: [], columnLayout: { order: [], hidden: [], widths: {}, pinnedLeft: [] } }),
  )
}

const headerTexts = () =>
  screen
    .getAllByRole('columnheader')
    .map((h) => h.textContent ?? '')
    .filter((text) => text !== '')

function LocationProbe() {
  const location = useLocation()
  return <div data-testid="location-search">{location.search}</div>
}

afterEach(() => {
  cleanup()
  window.localStorage.clear()
})

describe('Vehicles grid — the served schema is the column registry (KAN-461 PR-3)', () => {
  it('reads the schema, and shows by default exactly the schema\'s default-visible fields, in its order', async () => {
    const backend = installFakeBackend([searchRoute()])
    renderWithProviders(<VehiclesListPage />, { route: '/vehicles' })
    await screen.findByText('F-000001')

    expect(backend.callsTo(/^\/vehicle-mdm\/grid-schema$/, 'GET').length).toBeGreaterThan(0)
    const expected = SCHEMA.fields.filter((f) => f.defaultVisible).map((f) => tr(f.labelKey))
    expect(headerTexts()).toEqual(expected)
  })

  it('offers every schema field as a column (ADR-060), each sorting server-side, the plate among them', async () => {
    showEveryColumn()
    installFakeBackend([searchRoute()])
    renderWithProviders(<VehiclesListPage />, { route: '/vehicles' })
    await screen.findByText('F-000001')

    const headers = screen.getAllByRole('columnheader').filter((h) => h.textContent !== '')
    expect(headers.map((h) => h.textContent).sort()).toEqual(SCHEMA.fields.map((f) => tr(f.labelKey)).sort())
    expect(headers.filter((h) => !h.hasAttribute('aria-sort')).map((h) => h.textContent)).toEqual([])
    expect(headers.map((h) => h.textContent)).toContain('Kontrollschild')
    expect(SCHEMA.fields.find((f) => f.field === 'plate')).toMatchObject({ defaultVisible: true, sortable: true })
  })

  it('shows the plate by default and sorts by it on the server (KAN-1168)', async () => {
    const backend = installFakeBackend([searchRoute()])
    renderWithProviders(
      <>
        <LocationProbe />
        <VehiclesListPage />
      </>,
      { route: '/vehicles' },
    )
    await screen.findByText('F-000001')

    expect(screen.getByText('TI 245678')).toBeInTheDocument()
    const plate = screen.getAllByRole('columnheader').find((h) => h.textContent === tr('vehiclesList.columns.plate'))!
    await userEvent.click(plate)

    await waitFor(() => expect(backend.callsTo(SEARCH, 'GET').at(-1)?.params.get('sort')).toBe('plate:asc'))
    expect(screen.getByTestId('location-search').textContent).toContain('sort=plate%3Aasc')
  })

  it('sorting a worked-out column sends it to the API and writes it to the URL', async () => {
    const backend = installFakeBackend([searchRoute()])
    renderWithProviders(
      <>
        <LocationProbe />
        <VehiclesListPage />
      </>,
      { route: '/vehicles' },
    )
    await screen.findByText('F-000001')

    const make = screen.getAllByRole('columnheader').find((h) => h.textContent === tr('vehiclesList.columns.make'))!
    await userEvent.click(make)

    await waitFor(() => expect(backend.callsTo(SEARCH, 'GET').at(-1)?.params.get('sort')).toBe('make:asc'))
    expect(screen.getByTestId('location-search').textContent).toContain('sort=make%3Aasc')
  })
})

describe('Vehicles grid — filters are the schema\'s, sent as filter=field:op:value (KAN-461 PR-3)', () => {
  const filtersRoute = (predicates: object[]) => `/vehicles?filters=${encodeURIComponent(JSON.stringify(predicates))}`

  it('a filter chosen from «Filter» is sent to /vehicle-mdm/search, kept in the URL and counted (KAN-1207)', async () => {
    const user = userEvent.setup()
    const backend = installFakeBackend([searchRoute()])
    renderWithProviders(
      <>
        <LocationProbe />
        <VehiclesListPage />
      </>,
      { route: '/vehicles' },
    )
    await screen.findByText('F-000001')

    await user.click(screen.getByRole('button', { name: tr('common.gridToolbar.filter') }))
    const fields = await screen.findByRole('group', { name: tr('common.gridFilter.filterBy') })
    // Every schema field is offered, the plate among them (KAN-1168).
    expect(within(fields).getAllByRole('button').map((b) => b.textContent?.trim())).toEqual(SCHEMA.fields.map((f) => tr(f.labelKey)))
    await user.click(within(fields).getByRole('button', { name: tr('vehiclesList.columns.identifierKind') }))
    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByLabelText(tr('vehiclesList.identifierKind.vin'))).toBeInTheDocument()
    await user.click(within(dialog).getByLabelText(tr('vehiclesList.identifierKind.chassis_number')))

    await waitFor(() =>
      expect(listCalls(backend).at(-1)?.params.getAll('filter')).toEqual(['identifierKind:in:chassis_number']),
    )
    expect(screen.getByTestId('location-search').textContent).toContain('filters=')
    expect(await screen.findByRole('button', { name: i18n.t('common.gridToolbar.filterWithCount', { count: 1 }) })).toBeInTheDocument()
  })

  it('a link\'s predicates are each sent as one filter parameter', async () => {
    const backend = installFakeBackend([searchRoute()])
    renderWithProviders(<VehiclesListPage />, {
      route: filtersRoute([
        { id: 'a', fieldId: 'make', type: 'text', condition: 'contains', value: 'Alfa' },
        { id: 'b', fieldId: 'mileage', type: 'number', condition: 'atMost', value: 50000 },
      ]),
    })

    await waitFor(() =>
      expect(backend.callsTo(SEARCH, 'GET').at(-1)?.params.getAll('filter')).toEqual(['make:contains:Alfa', 'mileage:atMost:50000']),
    )
  })

  it('a plate predicate is sent as one filter parameter (KAN-1168)', async () => {
    const backend = installFakeBackend([searchRoute()])
    renderWithProviders(<VehiclesListPage />, {
      route: filtersRoute([{ id: 'p', fieldId: 'plate', type: 'text', condition: 'equals', value: 'ZH 12345' }]),
    })

    await waitFor(() =>
      expect(backend.callsTo(SEARCH, 'GET').at(-1)?.params.getAll('filter')).toEqual(['plate:equals:ZH 12345']),
    )
  })

  it('a predicate the grid does not offer is neither sent nor shown (ADR-102)', async () => {
    const backend = installFakeBackend([searchRoute()])
    renderWithProviders(<VehiclesListPage />, {
      route: filtersRoute([{ id: 'p', fieldId: 'kontrollschild', type: 'text', condition: 'equals', value: 'ZH 12345' }]),
    })
    await screen.findByText('F-000001')

    const calls = backend.callsTo(SEARCH, 'GET')
    expect(calls.length).toBeGreaterThan(0)
    expect(calls.every((c) => c.params.getAll('filter').length === 0)).toBe(true)
    // Nothing set: «Filter» carries no count, and «Alle» is the current tab.
    expect(screen.getByRole('button', { name: tr('common.gridToolbar.filter') })).toBeInTheDocument()
    expect(document.querySelector('[data-view-tab="all"]')?.getAttribute('aria-pressed')).toBe('true')
  })

  it('the grid under a resolved identifier keeps the user\'s filters', async () => {
    const hit: VehicleSearchResult = {
      resolved: { ...CAR, currentPlate: 'ZH 12345' },
      pickerCandidates: [],
      filtered: { items: [], nextCursor: null, total: 0, totalIsEstimate: false },
    }
    const backend = installFakeBackend([
      { method: 'GET', match: SEARCH, handler: (req) => (req.params.get('q') ? hit : page([CAR])) },
    ])
    renderWithProviders(<VehiclesListPage />, {
      route: `/vehicles?q=ZH%2012345&filters=${encodeURIComponent(
        JSON.stringify([{ id: 'a', fieldId: 'make', type: 'text', condition: 'contains', value: 'Alfa' }]),
      )}`,
    })

    await screen.findByText(tr('vehiclesList.resolved.title'))
    await waitFor(() => {
      const unfiltered = listCalls(backend).filter((c) => c.params.get('q') === '')
      expect(unfiltered.length).toBeGreaterThan(0)
      expect(unfiltered.every((c) => c.params.getAll('filter').join() === 'make:contains:Alfa')).toBe(true)
    })
  })
})

describe('Vehicles grid — cells (KAN-461 PR-3)', () => {
  let tz: string | undefined
  beforeAll(() => {
    // A first registration is a calendar day (KAN-333): it keeps its day west of Greenwich.
    tz = process.env.TZ
    process.env.TZ = 'Pacific/Honolulu'
  })
  afterAll(() => {
    if (tz === undefined) delete process.env.TZ
    else process.env.TZ = tz
  })

  const rowOf = (vehicleNumber: string) => screen.getByText(vehicleNumber).closest('[role="row"]') as HTMLElement

  it('renders each field formatted, translated and joined, and an empty one as «—»', async () => {
    showEveryColumn()
    installFakeBackend([searchRoute([CAR, BARE])])
    renderWithProviders(<VehiclesListPage />, { route: '/vehicles' })
    await screen.findByText('F-000001')

    const car = within(rowOf('F-000001'))
    expect(car.getByText('TI 245678')).toBeInTheDocument()
    expect(car.getByText('Alfa Romeo')).toBeInTheDocument()
    expect(car.getByText('Giulia')).toBeInTheDocument()
    expect(car.getByText('2.0 Veloce')).toBeInTheDocument()
    expect(car.getByText('01.04.2019')).toBeInTheDocument()
    expect(car.queryByText('31.03.2019')).not.toBeInTheDocument()
    expect(car.getByText(formatKilometres(48500))).toBeInTheDocument()
    expect(formatKilometres(48500)).toMatch(/^48.500 km$/)
    expect(car.getByText('123.456.789')).toBeInTheDocument()
    expect(car.getByText(tr('vehiclesList.identifierKind.vin'))).toBeInTheDocument()
    expect(car.getByText(tr('vehiclesList.matchStatus.matched'))).toBeInTheDocument()
    expect(car.getByText(tr('vehiclesList.status.active'))).toBeInTheDocument()
    expect(car.getByText('A1, B2')).toBeInTheDocument()
    expect(car.getByText('Anhängerkupplung, Standheizung')).toBeInTheDocument()
    expect(car.getByText('Nichtraucher')).toBeInTheDocument()
    // The provider's text in the UI language (German in tests).
    expect(car.getByText('Schiebedach')).toBeInTheDocument()

    const bare = within(rowOf('F-000002'))
    expect(bare.getByText(tr('vehiclesList.identifierKind.chassis_number'))).toBeInTheDocument()
    // plate, make, model, variant, first registration, mileage, Stammnummer,
    // type approval, three equipment lists.
    expect(bare.getAllByText('—')).toHaveLength(11)
    expect(bare.queryByText(tr('common.notSet'))).not.toBeInTheDocument()
    // No German, French or English text: the one it delivered.
    expect(bare.getByText('Tetto apribile')).toBeInTheDocument()
  })

  it('shows the provider\'s text in the UI language, else German first', async () => {
    showEveryColumn()
    installFakeBackend([searchRoute([CAR])])
    await i18n.loadLanguages('fr')
    renderWithProviders(<VehiclesListPage />, { route: '/vehicles' })
    await screen.findByText('F-000001')
    expect(within(rowOf('F-000001')).getByText('Schiebedach')).toBeInTheDocument()

    await act(async () => {
      await i18n.changeLanguage('fr')
    })
    try {
      expect(await within(rowOf('F-000001')).findByText('Toit ouvrant')).toBeInTheDocument()
    } finally {
      await act(async () => {
        await i18n.changeLanguage('de')
      })
    }
  })
})
