// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useLocation } from 'react-router-dom'
import i18n from '../../../../i18n'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { installFakeBackend, type FakeBackend, type FakeRequest } from '../../../../test/fakeBackend'
import { CatalogueBrowseGrid } from './CatalogueBrowseGrid'

// KAN-1207 (UIR-04, ADR-377): the catalogue grid on the toolbar line — «Alle Varianten» counted over the drill-down's
// scope, the search, «Filter» and every heading's filter sign, «Ansicht», refresh. The facets are still asked only
// once the user opens a filter (ADR-112 (4)), whichever way: «Filter» or a heading.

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
const VARIANTS = /\/catalogue\/variants$/
const FACETS_PATH = /\/catalogue\/facets$/
const VARIANT = {
  id: 'v1', brandId: 'b1', brandDisplayName: 'Volkswagen', modelGroupId: 'g1', modelGroupName: 'Golf', variantName: 'Golf GTI',
  modelYearFrom: 2021, modelYearTo: null, inProduction: true, vehicleKind: 'passenger_car', fuelType: 'petrol',
  bodyStyle: 'hatchback', drivetrain: 'fwd', transmission: 'automatic', typeApprovalNumbers: [],
  currentPrice: { amount: '42500.00', year: 2021, isNet: false }, spec: { ps: 245, displacementCcm: 1984, trimName: 'GTI' },
  updatedAt: '2026-01-01T00:00:00Z',
}
const BRANDS = { items: [{ name: 'Volkswagen', brandNr: '2', models: ['Golf'] }], state: 'ok' }
const MODEL_GROUPS = { items: [{ key: '104', name: 'Golf (2019-)', model: 'Golf', modelSearch: 'GOLF', productionYearFrom: 2019, productionYearTo: null }], state: 'ok' }
const FACETS = { browseAvailable: true, state: 'ok', coded: { transmission: [{ valueCode: 'automatic', count: 12 }, { valueCode: 'manual', count: 3 }] }, numeric: {} }
const SCOPED = '/catalogue?brand=Volkswagen'

function LocationProbe() {
  return <span data-testid="location">{useLocation().search}</span>
}

/** The scope holds 48 variants; a narrowed page (a search or a filter) holds one — or none for «leer». */
function serve(): FakeBackend {
  const page = (req: FakeRequest) => {
    const narrowed = req.params.has('q') || req.params.has('filter') || req.params.has('yearMin')
    const empty = req.params.get('q') === 'leer'
    return { items: empty ? [] : [VARIANT], nextCursor: null, total: empty ? 0 : narrowed ? 1 : 48, totalIsEstimate: false, browseAvailable: true, state: 'ok' }
  }
  return installFakeBackend([
    { method: 'GET', match: /\/catalogue\/brands$/, handler: () => BRANDS },
    { method: 'GET', match: /\/catalogue\/model-groups$/, handler: () => MODEL_GROUPS },
    { method: 'GET', match: FACETS_PATH, handler: () => FACETS },
    { method: 'GET', match: VARIANTS, handler: page },
    { method: 'GET', match: /\/reference-data\//, handler: () => ({ items: [], nextCursor: null }) },
  ])
}

function render(route = SCOPED) {
  return renderWithProviders(
    <>
      <CatalogueBrowseGrid mode="record" />
      <LocationProbe />
    </>,
    { route },
  )
}

afterEach(() => {
  window.localStorage.clear()
})

describe('the catalogue grid on the toolbar line (KAN-1207)', () => {
  it('«Alle Varianten» counts the scope from the page itself; the search, «Filter» and «Ansicht» are on the line', async () => {
    const backend = serve()
    render()
    await screen.findByText('Golf GTI')
    await waitFor(() => expect(all()).toHaveAttribute('aria-label', t('common.gridToolbar.viewWithCount', { label: t('catalogueBrowse.allVariantsView'), shown: '48' })))
    expect(all()).toHaveAttribute('aria-pressed', 'true')
    expect(document.querySelector('[data-grid-toolbar] input')).toHaveAttribute('placeholder', t('catalogueBrowse.searchPlaceholder'))
    expect(screen.getByRole('button', { name: t('common.gridToolbar.filter') })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: t('common.gridToolbar.view') })).toBeInTheDocument()
    // Nothing narrows the page: it is the count, no second read.
    expect(backend.callsTo(VARIANTS, 'GET')).toHaveLength(1)
  })

  it('with a filter set, «Alle Varianten» still counts the whole scope: one read of it, without the filter', async () => {
    const backend = serve()
    const filters = JSON.stringify([{ id: 'a', fieldId: 'kw', type: 'number', condition: 'atLeast', value: 110 }])
    render(`${SCOPED}&filters=${encodeURIComponent(filters)}`)
    await screen.findByText('Golf GTI')
    await waitFor(() => expect(all()).toHaveAttribute('aria-label', expect.stringMatching(/48/)))
    expect(all()).toHaveAttribute('aria-pressed', 'false')
    const reads = backend.callsTo(VARIANTS, 'GET')
    expect(reads.map((c) => c.params.getAll('filter'))).toEqual(expect.arrayContaining([['kw:atLeast:110'], []]))
    const countRead = reads.find((c) => !c.params.has('filter'))!
    expect(countRead.params.get('brand')).toBe('Volkswagen')
    expect(countRead.params.get('q')).toBeNull()
    expect(screen.getByRole('button', { name: t('common.gridToolbar.filterWithCount', { count: 1 }) })).toBeInTheDocument()
  })

  it('a coded column\'s heading filter asks for the facets — once, not before — and offers their values', async () => {
    const user = userEvent.setup()
    const backend = serve()
    render()
    await screen.findByText('Golf GTI')
    expect(backend.callsTo(FACETS_PATH)).toHaveLength(0)

    const grid = screen.getByRole('table')
    await user.click(within(grid).getByRole('button', { name: t('common.gridFilter.headingOpen', { column: t('catalogueBrowse.columns.transmission') }) }))
    await waitFor(() => expect(backend.callsTo(FACETS_PATH)).toHaveLength(1))
    expect(backend.callsTo(FACETS_PATH)[0].params.get('brand')).toBe('Volkswagen')
    const dialog = await screen.findByRole('dialog')
    // The facets' values, as the lists label them (none loaded here: the code, marked).
    expect(await within(dialog).findByText('⚠ manual')).toBeInTheDocument()
    expect(backend.callsTo(FACETS_PATH)).toHaveLength(1)
  })

  it('«Filter» asks for the facets too, once per scope', async () => {
    const user = userEvent.setup()
    const backend = serve()
    render()
    await screen.findByText('Golf GTI')
    await user.click(screen.getByRole('button', { name: t('common.gridToolbar.filter') }))
    await waitFor(() => expect(backend.callsTo(FACETS_PATH)).toHaveLength(1))
    await user.keyboard('{Escape}')
    await user.click(screen.getByRole('button', { name: t('common.gridToolbar.filter') }))
    await new Promise((resolve) => setTimeout(resolve, 100))
    expect(backend.callsTo(FACETS_PATH)).toHaveLength(1)
  })

  it('the filtered-empty state clears the search and the filters', async () => {
    const user = userEvent.setup()
    serve()
    const filters = JSON.stringify([{ id: 'a', fieldId: 'kw', type: 'number', condition: 'atLeast', value: 110 }])
    render(`${SCOPED}&q=leer&filters=${encodeURIComponent(filters)}`)
    await user.click(await screen.findByRole('button', { name: t('catalogueBrowse.emptyFilteredState.action') }))
    expect(await screen.findByText('Golf GTI')).toBeInTheDocument()
    expect(document.querySelector<HTMLInputElement>('[data-grid-toolbar] input')).toHaveValue('')
    await waitFor(() => expect(screen.getByTestId('location')).not.toHaveTextContent('filters='))
    await waitFor(() => expect(screen.getByTestId('location')).not.toHaveTextContent('q=leer'))
  })
})
