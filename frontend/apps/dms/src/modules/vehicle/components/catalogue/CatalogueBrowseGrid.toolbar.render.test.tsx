// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useLocation } from 'react-router-dom'
import i18n from '../../../../i18n'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { installFakeBackend, type FakeBackend, type FakeRequest, type FakeRoute } from '../../../../test/fakeBackend'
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
function serve(first: FakeRoute[] = []): FakeBackend {
  const page = (req: FakeRequest) => {
    const narrowed = req.params.has('q') || req.params.has('filter') || req.params.has('yearMin')
    const empty = req.params.get('q') === 'leer'
    return { items: empty ? [] : [VARIANT], nextCursor: null, total: empty ? 0 : narrowed ? 1 : 48, totalIsEstimate: false, browseAvailable: true, state: 'ok' }
  }
  return installFakeBackend([
    ...first,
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

  it('a filter keeps the count of the scope read before it, and asks for no read of its own', async () => {
    const user = userEvent.setup()
    const backend = serve()
    render()
    await screen.findByText('Golf GTI')
    await waitFor(() => expect(all()).toHaveAttribute('aria-label', expect.stringMatching(/48/)))

    await user.type(document.querySelector<HTMLInputElement>('[data-grid-toolbar] input')!, 'gti')
    await waitFor(() => expect(backend.callsTo(VARIANTS, 'GET').some((c) => c.params.get('q') === 'gti')).toBe(true))
    expect(await screen.findByText('Golf GTI')).toBeInTheDocument()
    await new Promise((resolve) => setTimeout(resolve, 100))
    // The scope's count stays: no read of the whole scope while the search narrows it.
    expect(all()).toHaveAttribute('aria-label', expect.stringMatching(/48/))
    expect(backend.callsTo(VARIANTS, 'GET').filter((c) => !c.params.has('q'))).toHaveLength(1)
  })

  it('a link that opens narrowed shows «Alle Varianten» without a count — no read stores rows nobody sees', async () => {
    const backend = serve()
    const filters = JSON.stringify([{ id: 'a', fieldId: 'kw', type: 'number', condition: 'atLeast', value: 110 }])
    render(`${SCOPED}&filters=${encodeURIComponent(filters)}`)
    await screen.findByText('Golf GTI')
    await new Promise((resolve) => setTimeout(resolve, 100))
    expect(backend.callsTo(VARIANTS, 'GET').map((c) => c.params.getAll('filter'))).toEqual([['kw:atLeast:110']])
    expect(all()).not.toHaveAttribute('aria-label')
    expect(all()).toHaveAttribute('aria-pressed', 'false')
    expect(screen.getByRole('button', { name: t('common.gridToolbar.filterWithCount', { count: 1 }) })).toBeInTheDocument()
  })

  it('a coded heading says «Lädt…» until the facets arrive, then offers their values', async () => {
    const user = userEvent.setup()
    let release: () => void = () => {}
    const facetsHeld = new Promise<void>((resolve) => {
      release = resolve
    })
    serve([{ method: 'GET', match: FACETS_PATH, handler: async () => {
      await facetsHeld
      return FACETS
    } }])
    render()
    await screen.findByText('Golf GTI')
    await user.click(within(screen.getByRole('table')).getByRole('button', { name: t('common.gridFilter.headingOpen', { column: t('catalogueBrowse.columns.transmission') }) }))
    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByText(t('common.loading'))).toBeInTheDocument()
    release()
    expect(await within(dialog).findByText('⚠ manual')).toBeInTheDocument()
  })

  it('a coded field the facets leave without a value offers no heading filter', async () => {
    const user = userEvent.setup()
    serve()
    render()
    await screen.findByText('Golf GTI')
    const grid = screen.getByRole('table')
    const heading = (key: string) => t('common.gridFilter.headingOpen', { column: t(`catalogueBrowse.columns.${key}`) })
    // Before the facets: every coded column offers its filter.
    expect(within(grid).getByRole('button', { name: heading('bodyStyle') })).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: t('common.gridToolbar.filter') }))
    // The facets hold the gearbox only: the body style has nothing to pick.
    await waitFor(() => expect(within(grid).queryByRole('button', { name: heading('bodyStyle') })).toBeNull())
    expect(within(grid).getByRole('button', { name: heading('transmission') })).toBeInTheDocument()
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
