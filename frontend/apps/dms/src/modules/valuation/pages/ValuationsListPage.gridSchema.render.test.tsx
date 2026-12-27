// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { useLocation } from 'react-router-dom'
import { cleanup, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { mirrorKey } from '../../../test/SignedIn'
import { installFakeBackend, status, type FakeRoute } from '../../../test/fakeBackend'
import gridSchemas from '../../../api/gridSchemas.json'
import type { GridSchemaRead, ValuationRead } from '../../../api/types'
import { ValuationsListPage } from './ValuationsListPage'

// KAN-461 PR-4a (ADR-179, ADR-060): the Valuations grid takes its default
// visibility, sortable headers and filter fields from the served schema
// (`GET /valuations/grid-schema`), and sends each filter as one
// `filter=field:op[:value]` to `/valuations`, beside the chips and the search.
// The plate typed on the valuation is a column shown by default, sorting and filtering on the
// server (Anto, 2026-12-15, KAN-461).

// jsdom has no layout: render every row.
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

const SCHEMA = (gridSchemas as Record<string, GridSchemaRead>)['/v1/valuations']
const GRID_STORAGE_KEY = mirrorKey('dms.preferences.grid.valuations.list')
const LIST = /^\/valuations$/
const tr = (key: string) => i18n.t(key)

const VALUATION = {
  id: 'val-1', valuationNumber: 'B-000001', status: 'valid', source: 'auto_i_dat', hasSignedContract: false,
  contactId: null, contactLabel: 'Didier Perrin', vehicleId: null, vehicleMake: 'Skoda', vehicleModel: 'Octavia',
  vehicleTrim: 'RS', vehicleVin: 'TMBZZZ1ZZKA000001', vehicleFirstRegistration: '2019-04-01', vehiclePlate: 'ZH12345',
  mileage: 61000, finalOffer: '14500.00', providerValue: '15800.00', note: 'Steinschlag Frontscheibe', deductions: [],
  version: 1, validFrom: '2026-12-01', validUntil: '2026-12-31T22:59:59Z', usedAt: null,
  createdAt: '2026-12-01T09:30:00Z', updatedAt: '2026-12-02T09:30:00Z', configurationLabel: null,
} as unknown as ValuationRead

const listRoute = (items: ValuationRead[] = [VALUATION]): FakeRoute => ({
  method: 'GET',
  match: LIST,
  handler: () => ({ items, nextCursor: null, total: items.length, totalIsEstimate: false }),
})

/** A stored layout that hides nothing: every column of the registry shows. */
function showEveryColumn() {
  window.localStorage.setItem(
    GRID_STORAGE_KEY,
    JSON.stringify({ schemaVersion: 1, sort: [], columnLayout: { order: [], hidden: [], widths: {}, pinnedLeft: [] } }),
  )
}

const headers = () => screen.getAllByRole('columnheader').filter((h) => (h.textContent ?? '') !== '')

function LocationProbe() {
  const location = useLocation()
  return <div data-testid="location-search">{location.search}</div>
}

afterEach(() => {
  cleanup()
  window.localStorage.clear()
})

describe('Valuations grid — the served schema is the column registry (KAN-461 PR-4a)', () => {
  it("reads the schema and shows by default exactly the schema's default-visible fields, in its order", async () => {
    const backend = installFakeBackend([listRoute()])
    renderWithProviders(<ValuationsListPage />, { route: '/valuations' })
    await screen.findByText('B-000001')

    expect(backend.callsTo(/^\/valuations\/grid-schema$/, 'GET').length).toBeGreaterThan(0)
    expect(headers().map((h) => h.textContent)).toEqual(SCHEMA.fields.filter((f) => f.defaultVisible).map((f) => tr(f.labelKey)))
  })

  it('offers every schema field as a column (ADR-060), each sorting server-side, the plate included', async () => {
    showEveryColumn()
    installFakeBackend([listRoute()])
    renderWithProviders(<ValuationsListPage />, { route: '/valuations' })
    await screen.findByText('B-000001')

    expect(headers().map((h) => h.textContent).sort()).toEqual(SCHEMA.fields.map((f) => tr(f.labelKey)).sort())
    expect(headers().filter((h) => !h.hasAttribute('aria-sort')).map((h) => h.textContent)).toEqual([])
    const row = within(screen.getByText('B-000001').closest('[role="row"]') as HTMLElement)
    expect(row.getByText('Steinschlag Frontscheibe')).toBeInTheDocument()
    expect(row.getByText('TMBZZZ1ZZKA000001')).toBeInTheDocument()
    expect(row.getByText('01.04.2019')).toBeInTheDocument()
    // Stored as typed before KAN-948, shown in the register's spelling.
    expect(row.getByText('ZH 12345')).toBeInTheDocument()
  })

  it('shows the plate by default, sorts by it and sends its filter (Anto, 2026-12-15, KAN-461)', async () => {
    const backend = installFakeBackend([listRoute()])
    renderWithProviders(<ValuationsListPage />, {
      route: `/valuations?filters=${encodeURIComponent(
        JSON.stringify([{ id: 'p', fieldId: 'vehiclePlate', type: 'text', condition: 'equals', value: 'zh 12345' }]),
      )}`,
    })
    const row = within((await screen.findByText('B-000001')).closest('[role="row"]') as HTMLElement)
    expect(row.getByText('ZH 12345')).toBeInTheDocument()
    expect(SCHEMA.fields.find((f) => f.field === 'vehiclePlate')?.defaultVisible).toBe(true)
    await waitFor(() =>
      expect(backend.callsTo(LIST, 'GET').at(-1)?.params.getAll('filter')).toEqual(['vehiclePlate:equals:zh 12345']),
    )

    await userEvent.click(headers().find((h) => h.textContent === tr('valuationsList.columns.plate'))!)

    await waitFor(() => expect(backend.callsTo(LIST, 'GET').at(-1)?.params.get('sort')).toBe('vehiclePlate:asc'))
  })

  it('sorting the worked-out status sends it to the API and writes it to the URL (U-10)', async () => {
    const backend = installFakeBackend([listRoute()])
    renderWithProviders(
      <>
        <LocationProbe />
        <ValuationsListPage />
      </>,
      { route: '/valuations' },
    )
    await screen.findByText('B-000001')

    await userEvent.click(headers().find((h) => h.textContent === tr('valuationsList.columns.status'))!)

    await waitFor(() => expect(backend.callsTo(LIST, 'GET').at(-1)?.params.get('sort')).toBe('status:asc'))
    expect(screen.getByTestId('location-search').textContent).toContain('sort=status%3Aasc')
  })

  it('a sort on a field the API does not sort is not sent', async () => {
    const backend = installFakeBackend([listRoute()])
    renderWithProviders(<ValuationsListPage />, { route: '/valuations?sort=kontrollschild:asc' })
    await screen.findByText('B-000001')

    const calls = backend.callsTo(LIST, 'GET')
    expect(calls.length).toBeGreaterThan(0)
    expect(calls.every((c) => c.params.get('sort') === null)).toBe(true)
  })
})

describe("Valuations grid — filters are the schema's, sent as filter=field:op:value (KAN-461 PR-4a)", () => {
  const filtersRoute = (predicates: object[], extra = '') =>
    `/valuations?filters=${encodeURIComponent(JSON.stringify(predicates))}${extra}`

  // KAN-1207: the one filter editor, from «Filter» (every schema field) and from a heading's sign.
  it('«Filter» offers every field of the served schema', async () => {
    const user = userEvent.setup()
    installFakeBackend([listRoute()])
    renderWithProviders(<ValuationsListPage />, { route: '/valuations' })
    await screen.findByText('B-000001')

    await user.click(screen.getByRole('button', { name: tr('common.gridToolbar.filter') }))
    const fields = await screen.findByRole('group', { name: tr('common.gridFilter.filterBy') })
    expect(within(fields).getAllByRole('button').map((b) => b.textContent?.trim())).toEqual(SCHEMA.fields.map((f) => tr(f.labelKey)))
  })

  it('a status ticked from its heading is sent, kept in the URL and counted on «Filter»', async () => {
    const user = userEvent.setup()
    const backend = installFakeBackend([listRoute()])
    renderWithProviders(
      <>
        <LocationProbe />
        <ValuationsListPage />
      </>,
      { route: '/valuations' },
    )
    await screen.findByText('B-000001')

    await user.click(screen.getByRole('button', { name: i18n.t('common.gridFilter.headingOpen', { column: tr('valuationsList.columns.status') }) }))
    const dialog = await screen.findByRole('dialog')
    for (const status of ['draft', 'valid', 'expired', 'used']) {
      expect(within(dialog).getByLabelText(tr(`valuationEnums.status.${status}`))).toBeInTheDocument()
    }
    await user.click(within(dialog).getByLabelText(tr('valuationEnums.status.expired')))

    await waitFor(() => expect(backend.callsTo(LIST, 'GET').at(-1)?.params.getAll('filter')).toEqual(['status:in:expired']))
    expect(screen.getByTestId('location-search').textContent).toContain('filters=')
    expect(await screen.findByRole('button', { name: i18n.t('common.gridToolbar.filterWithCount', { count: 1 }) })).toBeInTheDocument()
  })

  it("a link's predicates are each sent as one filter parameter, with the chip and the search", async () => {
    const backend = installFakeBackend([listRoute()])
    renderWithProviders(<ValuationsListPage />, {
      route: filtersRoute(
        [
          { id: 'a', fieldId: 'vehicleMake', type: 'text', condition: 'contains', value: 'Sko' },
          { id: 'b', fieldId: 'finalOffer', type: 'number', condition: 'atMost', value: 20000 },
        ],
        '&chip=unattached&q=Octavia',
      ),
    })

    await waitFor(() => {
      const last = backend.callsTo(LIST, 'GET').at(-1)
      expect(last?.params.getAll('filter')).toEqual(['vehicleMake:contains:Sko', 'finalOffer:atMost:20000.00'])
      expect(last?.params.get('chip')).toBe('unattached')
      expect(last?.params.get('q')).toBe('Octavia')
    })
  })

  it('a predicate the grid does not offer is neither sent nor shown (ADR-102)', async () => {
    const backend = installFakeBackend([listRoute()])
    renderWithProviders(<ValuationsListPage />, {
      route: filtersRoute([{ id: 'p', fieldId: 'kontrollschild', type: 'text', condition: 'equals', value: 'ZH 12345' }]),
    })
    await screen.findByText('B-000001')

    const calls = backend.callsTo(LIST, 'GET')
    expect(calls.length).toBeGreaterThan(0)
    expect(calls.every((c) => c.params.getAll('filter').length === 0)).toBe(true)
    // Nothing set: «Filter» carries no count.
    expect(screen.getByRole('button', { name: tr('common.gridToolbar.filter') })).toBeInTheDocument()
  })

  it('the filtered empty state resets the search, the filter and the chip', async () => {
    const user = userEvent.setup()
    const backend = installFakeBackend([
      { method: 'GET', match: LIST, handler: (req) => ({ items: req.params.get('chip') ? [] : [VALUATION], nextCursor: null, total: 0, totalIsEstimate: false }) },
    ])
    renderWithProviders(<ValuationsListPage />, {
      route: filtersRoute([{ id: 'a', fieldId: 'status', type: 'select', condition: 'is', value: 'used' }], '&chip=expired'),
    })

    await user.click(await screen.findByRole('button', { name: tr('valuationsList.emptyFilteredState.action') }))

    await waitFor(() => {
      const last = backend.callsTo(LIST, 'GET').at(-1)
      expect(last?.params.get('chip')).toBeNull()
      expect(last?.params.getAll('filter')).toEqual([])
    })
    expect(await screen.findByText('B-000001')).toBeInTheDocument()
  })

  it('a failed schema read is said with a retry that reads it again, never an endless skeleton', async () => {
    let schemaUp = false
    const backend = installFakeBackend([
      {
        method: 'GET',
        match: /^\/valuations\/grid-schema$/,
        handler: () => (schemaUp ? SCHEMA : status(503, { error: { code: 'unavailable', message: 'down', details: null } })),
      },
      listRoute(),
    ])
    renderWithProviders(<ValuationsListPage />, { route: '/valuations' })

    expect(await screen.findByText(tr('valuationsList.loadError'))).toBeInTheDocument()
    // The list waits for the schema; only the tabs' one-row counts (KAN-1207) have read.
    expect(backend.callsTo(LIST, 'GET').filter((c) => c.params.get('limit') !== '1')).toHaveLength(0)

    schemaUp = true
    await userEvent.click(screen.getByRole('button', { name: tr('common.retry') }))

    expect(await screen.findByText('B-000001')).toBeInTheDocument()
    expect(screen.queryByText(tr('valuationsList.loadError'))).not.toBeInTheDocument()
  })
})
