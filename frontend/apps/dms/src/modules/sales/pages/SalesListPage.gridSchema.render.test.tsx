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
import type { GridSchemaRead, SalesDealRead } from '../../../api/types'
import { SalesListPage } from './SalesListPage'

// KAN-461 PR-4c (ADR-179, ADR-060): «Offerten & Verträge» takes its default visibility,
// sortable headers and filter fields from the served schema (`GET /sales/deals/grid-schema`),
// and sends each filter as one `filter=field:op[:value]` to `/sales/deals`, ANDed with the
// chips and the search. One «Offen» finds an open offer and a pending contract.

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

const SCHEMA = (gridSchemas as Record<string, GridSchemaRead>)['/v1/sales/deals']
const GRID_STORAGE_KEY = mirrorKey('dms.preferences.grid.sales.deals.list')
const LIST = /^\/sales\/deals$/
const tr = (key: string) => i18n.t(key)

const DEAL = {
  id: 'd-1', entityType: 'contract', number: 'C-000007', status: 'pending', offerId: 'o-1', offerNumber: 'O-26-0011',
  contractId: 'c-1', contractNumber: 'C-000007', contactId: 'k-1', contactLabel: 'Didier Perrin', contactLocality: null,
  vehicleLabel: 'Skoda Octavia RS', stockItemLabel: 'L-0042', vehicleChangedAt: null, contractSignedAt: null,
  ownerUserId: 'u-1', ownerLabel: 'Meier Beat', grossPrice: '31900.00', margin: '2100.00', documentsCount: 3,
  createdAt: '2026-12-01T09:30:00Z', updatedAt: '2026-12-02T09:30:00Z',
} as unknown as SalesDealRead

const listRoute = (items: SalesDealRead[] = [DEAL]): FakeRoute => ({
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
const listCalls = (backend: ReturnType<typeof installFakeBackend>) =>
  backend.callsTo(LIST, 'GET').filter((c) => c.params.get('limit') === '50')

function LocationProbe() {
  const location = useLocation()
  return <div data-testid="location-search">{location.search}</div>
}

afterEach(() => {
  cleanup()
  window.localStorage.clear()
})

describe('Sales grid — the served schema is the column registry (KAN-461 PR-4c)', () => {
  it("reads the schema and shows by default exactly the schema's default-visible fields, in its order", async () => {
    const backend = installFakeBackend([listRoute()])
    renderWithProviders(<SalesListPage />, { route: '/sales' })
    await screen.findByText('Didier Perrin')

    expect(backend.callsTo(/^\/sales\/deals\/grid-schema$/, 'GET').length).toBeGreaterThan(0)
    expect(headers().map((h) => h.textContent)).toEqual(SCHEMA.fields.filter((f) => f.defaultVisible).map((f) => tr(f.labelKey)))
  })

  it('offers every schema field as a column (ADR-060), each sorting server-side', async () => {
    showEveryColumn()
    installFakeBackend([listRoute()])
    renderWithProviders(<SalesListPage />, { route: '/sales' })
    await screen.findByText('Didier Perrin')

    expect(headers().map((h) => h.textContent).sort()).toEqual(SCHEMA.fields.map((f) => tr(f.labelKey)).sort())
    expect(headers().filter((h) => !h.hasAttribute('aria-sort')).map((h) => h.textContent)).toEqual([])
    const row = within(screen.getByText('Didier Perrin').closest('[role="row"]') as HTMLElement)
    expect(row.getByText('O-26-0011')).toBeInTheDocument()
    expect(row.getByText('L-0042')).toBeInTheDocument()
    expect(row.getByText('3')).toBeInTheDocument()
  })

  it('sorting the status sends it to the API and writes it to the URL', async () => {
    const backend = installFakeBackend([listRoute()])
    renderWithProviders(
      <>
        <LocationProbe />
        <SalesListPage />
      </>,
      { route: '/sales' },
    )
    await screen.findByText('Didier Perrin')

    await userEvent.click(headers().find((h) => h.textContent === tr('salesList.columns.status'))!)

    await waitFor(() => expect(listCalls(backend).at(-1)?.params.get('sort')).toBe('status:asc'))
    expect(screen.getByTestId('location-search').textContent).toContain('sort=status%3Aasc')
  })

  it('a sort on a field the API does not sort is not sent', async () => {
    const backend = installFakeBackend([listRoute()])
    renderWithProviders(<SalesListPage />, { route: '/sales?sort=kontrollschild:asc' })
    await screen.findByText('Didier Perrin')

    const calls = listCalls(backend)
    expect(calls.length).toBeGreaterThan(0)
    expect(calls.every((c) => c.params.get('sort') === null)).toBe(true)
  })

  it('a schema that cannot be read says so instead of an endless skeleton', async () => {
    installFakeBackend([listRoute(), { method: 'GET', match: /^\/sales\/deals\/grid-schema$/, handler: () => status(500, {}) }])
    renderWithProviders(<SalesListPage />, { route: '/sales' })

    expect(await screen.findByText(tr('salesList.loadError'))).toBeInTheDocument()
  })
})

describe("Sales grid — filters are the schema's, sent as filter=field:op:value (KAN-461 PR-4c)", () => {
  const filtersRoute = (predicates: object[], extra = '') =>
    `/sales?filters=${encodeURIComponent(JSON.stringify(predicates))}${extra}`

  it('the status offers the list\'s four, one «Offen» for an open offer and a pending contract', () => {
    const status = SCHEMA.fields.find((f) => f.field === 'status')!
    expect(status.options!.map((o) => o.value)).toEqual(['open', 'confirmed', 'invoiced', 'cancelled'])
    expect(tr(status.options![0].labelKey)).toBe(tr('salesEnums.dealStatus.pending'))
  })

  it('a filter from a link is sent ANDed with the chip and the search', async () => {
    const backend = installFakeBackend([listRoute()])
    renderWithProviders(<SalesListPage />, {
      route: filtersRoute(
        [
          { id: 'a', fieldId: 'status', type: 'select', condition: 'is', value: 'open' },
          { id: 'b', fieldId: 'grossPrice', type: 'number', condition: 'atLeast', value: 30000 },
        ],
        '&type=contract&q=octavia',
      ),
    })
    await screen.findByText('Didier Perrin')

    await waitFor(() => {
      const call = listCalls(backend).at(-1)!
      expect(call.params.getAll('filter')).toEqual(['status:is:open', 'grossPrice:atLeast:30000.00'])
      expect(call.params.get('entityType')).toBe('contract')
      expect(call.params.get('q')).toBe('octavia')
    })
  })

  it('a filter on a field the schema does not offer is neither sent nor shown', async () => {
    const backend = installFakeBackend([listRoute()])
    renderWithProviders(<SalesListPage />, {
      route: filtersRoute([{ id: 'x', fieldId: 'contactLocality', type: 'text', condition: 'contains', value: 'Bern' }]),
    })
    await screen.findByText('Didier Perrin')

    const calls = listCalls(backend)
    expect(calls.length).toBeGreaterThan(0)
    expect(calls.every((c) => c.params.getAll('filter').length === 0)).toBe(true)
  })
})
