// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import type { FilterPredicate } from '@nexotec/ui-kit'
import userEvent from '@testing-library/user-event'
import i18n from '../../../../i18n'
import { SavedViewUrlProbe, applySavedView, expectViewInUrl, seedSavedView } from '../../../../test/savedViewUrl'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { mirrorKey } from '../../../../test/SignedIn'
import { installFakeBackend, status, type FakeRequest, type FakeRoute } from '../../../../test/fakeBackend'
import { CatalogueBrowseGrid } from './CatalogueBrowseGrid'

// KAN-160 exit criterion 2: the catalogue's price column renders through
// formatCurrencyChf, and the ui-kit DataGrid's footer total through the
// kit's own formatNumber — `12'500`-style under the French UI, never the
// runtime's fr-CH CLDR data (narrow-space grouping, comma decimal).

// jsdom has no layout → TanStack Virtual renders zero rows. Mock it so the
// grid actually shows its rows (same mock as ConfiguratorOverlay's test).
vi.mock('@tanstack/react-virtual', () => ({
  useVirtualizer: ({ count, estimateSize }: { count: number; estimateSize: () => number }) => {
    const size = estimateSize()
    return {
      getVirtualItems: () =>
        Array.from({ length: count }, (_, index) => ({ index, key: index, start: index * size, size })),
      getTotalSize: () => count * size,
      measure: () => {},
    }
  },
}))

const VARIANT = {
  id: 'v1',
  brandId: 'b1',
  brandDisplayName: 'Volkswagen',
  modelGroupId: 'g1',
  modelGroupName: 'Golf',
  variantName: 'Golf GTI',
  modelYearFrom: 2021,
  modelYearTo: null,
  inProduction: true,
  vehicleKind: 'passenger_car',
  fuelType: 'petrol',
  bodyStyle: 'hatchback',
  drivetrain: 'fwd',
  transmission: 'automatic',
  typeApprovalNumbers: [],
  currentPrice: { amount: '42500.00', year: 2021, isNet: false },
  spec: { ps: 245, displacementCcm: 1984, trimName: 'GTI' },
  updatedAt: '2026-01-01T00:00:00Z',
}

afterEach(async () => {
  await i18n.changeLanguage('de')
})

// KAN-548: the drill-down is live on the provider — a brand list per vehicle
// kind, the model groups of a brand, the facets per field, one page of
// variants — each a `state`; the grid asks for variants only once a brand is
// chosen (the route below carries `brand=Volkswagen`).
const BRANDS = { items: [{ name: 'Audi', brandNr: '1', models: ['A3'] }, { name: 'Volkswagen', brandNr: '2', models: ['Golf'] }], state: 'ok' }
const MODEL_GROUPS = {
  items: [{ key: '104', name: 'Golf (2019-)', model: 'Golf', modelSearch: 'GOLF', productionYearFrom: 2019, productionYearTo: null }],
  state: 'ok',
}
const FACETS = { browseAvailable: true, state: 'ok', coded: {}, numeric: {} }
const PAGE = (total = 1) => ({ items: [VARIANT], nextCursor: null, total, totalIsEstimate: false, browseAvailable: true, state: 'ok' })
const SCOPED = '/catalogue?brand=Volkswagen'

describe('CatalogueBrowseGrid', () => {
  it("renders the price as CHF 42'500.00 and the footer total as 12'500 under the French UI", async () => {
    await i18n.changeLanguage('fr')
    installFakeBackend([
      { method: 'GET', match: /\/catalogue\/brands$/, handler: () => BRANDS },
      { method: 'GET', match: /\/catalogue\/model-groups$/, handler: () => MODEL_GROUPS },
      { method: 'GET', match: /\/catalogue\/facets$/, handler: () => FACETS },
      { method: 'GET', match: /\/catalogue\/variants$/, handler: () => PAGE(12500) },
      { method: 'GET', match: /\/reference-data\//, handler: () => ({ items: [], nextCursor: null }) },
    ])

    renderWithProviders(<CatalogueBrowseGrid mode="build" />, { route: SCOPED })

    // The list price is hidden by default since KAN-917 (the brand tree delivers none): show it.
    await screen.findByText('Golf GTI')
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: i18n.t('common.gridToolbar.view') }))
    await user.click(screen.getByRole('checkbox', { name: i18n.t('catalogueBrowse.columns.basePrice') }))
    expect(await screen.findByText("CHF 42'500.00")).toBeInTheDocument()
    expect(screen.getAllByText((_, el) => el?.tagName === 'SPAN' && /12'500/.test(el.textContent ?? '')).length).toBeGreaterThan(0)
    // The «Alle Varianten» tab counts it too, the same way (KAN-1207).
    expect(document.querySelector('[data-view-tab="all"]')).toHaveAttribute('aria-label', expect.stringMatching(/12'500/))
  })
})

// KAN-239 — the API caps a page at 100 (`le: 100`) and answers anything
// above with 422, exactly as this fake does. The grid once asked for the
// reference lists with `limit=200`, swallowed the 422 and showed raw codes.
function capped(pages: unknown[][]) {
  return (req: FakeRequest) => {
    if (Number(req.params.get('limit') ?? '50') > 100) {
      return status(422, { code: 'validation_error', message: 'limit: less_than_equal', details: [] })
    }
    const index = Number(req.params.get('cursor') ?? '0')
    return { items: pages[index], nextCursor: index + 1 < pages.length ? String(index + 1) : null }
  }
}

const refValue = (valueCode: string, labelDe: string, labelFr: string) => ({
  id: `rv-${valueCode}`,
  valueCode,
  labelDe,
  labelFr,
  labelIt: labelDe,
  labelEn: labelDe,
  sortOrder: 0,
  active: true,
})

function catalogueRoutes(referenceData: FakeRoute[]): FakeRoute[] {
  return [
    { method: 'GET', match: /\/catalogue\/brands$/, handler: () => BRANDS },
    { method: 'GET', match: /\/catalogue\/model-groups$/, handler: () => MODEL_GROUPS },
    { method: 'GET', match: /\/catalogue\/facets$/, handler: () => FACETS },
    { method: 'GET', match: /\/catalogue\/variants$/, handler: () => PAGE() },
    ...referenceData,
    { method: 'GET', match: /\/reference-data\//, handler: capped([[]]) },
  ]
}

describe('CatalogueBrowseGrid reference labels (KAN-239)', () => {
  it('shows translated labels, fetched page by page within the API cap', async () => {
    await i18n.changeLanguage('fr')
    const backend = installFakeBackend(
      catalogueRoutes([
        {
          method: 'GET',
          match: /\/reference-data\/fuel_type$/,
          handler: capped([[refValue('diesel', 'Diesel', 'Diesel')], [refValue('petrol', 'Benzin', 'Essence')]]),
        },
        {
          method: 'GET',
          match: /\/reference-data\/body_style$/,
          handler: capped([[refValue('hatchback', 'Kompaktwagen', 'Compacte')]]),
        },
      ]),
    )

    renderWithProviders(<CatalogueBrowseGrid mode="build" />, { route: SCOPED })

    expect(await screen.findByText('Essence')).toBeInTheDocument()
    // Body style is shown by default since KAN-917: with gearbox and doors it tells two rows apart.
    const user = userEvent.setup()
    expect(screen.getByText('Compacte')).toBeInTheDocument()
    expect(screen.queryByText('petrol')).not.toBeInTheDocument()
    expect(screen.queryByText(i18n.t('catalogueBrowse.labelsLoadError.title'))).not.toBeInTheDocument()
    // KAN-940: the grid's lists travel in one batched read, not one per list.
    expect(backend.callsTo(/\/reference-data/).map((call) => call.pathname)).toEqual(['/reference-data'])

    // The brand drill-down lists the provider's brands for the vehicle kind.
    await user.click(screen.getByRole('textbox', { name: i18n.t('catalogueBrowse.drilldown.brand') }))
    expect(await screen.findByRole('option', { name: 'Audi' })).toBeInTheDocument()
  })

  it('KAN-917: Fahrzeugart never shows the raw key — not while the lists load, not after', async () => {
    let release: () => void = () => {}
    const loaded = new Promise<void>((resolve) => {
      release = resolve
    })
    installFakeBackend(
      catalogueRoutes([
        {
          method: 'GET',
          match: /\/reference-data\/vehicle_kind$/,
          handler: async (req) => {
            await loaded
            return capped([[refValue('passenger_car', 'Personenwagen', 'Voiture de tourisme')]])(req)
          },
        },
      ]),
    )

    renderWithProviders(<CatalogueBrowseGrid mode="build" />, { route: SCOPED })

    const kind = screen.getByRole('textbox', { name: i18n.t('catalogueBrowse.drilldown.vehicleKind') })
    expect(kind).not.toHaveValue('passenger_car')
    release()
    await waitFor(() => expect(kind).toHaveValue('Personenwagen'))
  })

  it('KAN-917: a model group the mode does not offer is let go, never kept as the scope', async () => {
    const backend = installFakeBackend(catalogueRoutes([]))

    renderWithProviders(<CatalogueBrowseGrid mode="build" />, { route: `${SCOPED}&modelGroup=999` })

    await waitFor(() => {
      const last = backend.callsTo(/\/catalogue\/variants$/).at(-1)
      expect(last?.params.get('modelGroupKey')).toBeNull()
    })
    expect(screen.getByRole('textbox', { name: i18n.t('catalogueBrowse.drilldown.modelGroup') })).toHaveValue('')
  })

  const emptyPage = () =>
    installFakeBackend([
      { method: 'GET', match: /\/catalogue\/variants$/, handler: () => ({ ...PAGE(0), items: [] }) },
      ...catalogueRoutes([]),
    ])

  const hintText = () =>
    `${i18n.t('catalogueBrowse.emptyStateBuild.description')} ${i18n.t('catalogueBrowse.emptyStateBuild.currentOnlyHint')}`

  it('KAN-917, KAN-932: an empty «Neuwagen» page says no version is built and points to «Nur aktuelle Modelle»', async () => {
    emptyPage()

    renderWithProviders(<CatalogueBrowseGrid mode="build" />, { route: SCOPED })

    expect(await screen.findByText(hintText())).toBeInTheDocument()
    expect(screen.queryByText(i18n.t('catalogueBrowse.emptyState.description'))).not.toBeInTheDocument()
  })

  it('KAN-917: an empty «Gebrauchtwagen» page keeps «the provider lists none»', async () => {
    emptyPage()

    renderWithProviders(<CatalogueBrowseGrid mode="record" />, { route: SCOPED })

    expect(await screen.findByText(i18n.t('catalogueBrowse.emptyState.description'))).toBeInTheDocument()
  })

  const toggle = () => screen.getByRole('switch', { name: i18n.t('catalogueBrowse.drilldown.currentOnly') })

  it('KAN-932: «Neuwagen» turns «Nur aktuelle Modelle» on by default and sends it to all three reads', async () => {
    const backend = installFakeBackend(catalogueRoutes([]))

    renderWithProviders(<CatalogueBrowseGrid mode="build" />, { route: SCOPED })

    await screen.findByText('Golf GTI')
    expect(toggle()).toBeChecked()
    expect(backend.callsTo(/\/catalogue\/variants$/).at(-1)?.params.get('currentOnly')).toBe('true')
    expect(backend.callsTo(/\/catalogue\/model-groups$/).at(-1)?.params.get('currentOnly')).toBe('true')
    expect(backend.callsTo(/\/catalogue\/variants$/).at(-1)?.params.get('mode')).toBe('build')
  })

  it('KAN-932: turned off in «Neuwagen», the page lists every version and stays in build mode', async () => {
    const backend = installFakeBackend(catalogueRoutes([]))
    const user = userEvent.setup()

    renderWithProviders(<CatalogueBrowseGrid mode="build" />, { route: SCOPED })

    await screen.findByText('Golf GTI')
    await user.click(toggle())
    await waitFor(() => expect(backend.callsTo(/\/catalogue\/variants$/).at(-1)?.params.get('currentOnly')).toBe('false'))
    const last = backend.callsTo(/\/catalogue\/variants$/).at(-1)
    expect(last?.params.get('mode')).toBe('build')
    await waitFor(() => expect(backend.callsTo(/\/catalogue\/model-groups$/).at(-1)?.params.get('currentOnly')).toBe('false'))
    expect(toggle()).not.toBeChecked()
  })

  it('KAN-932: «Gebrauchtwagen» turns it off by default; turned on, it narrows the page', async () => {
    const backend = installFakeBackend(catalogueRoutes([]))
    const user = userEvent.setup()

    renderWithProviders(<CatalogueBrowseGrid mode="record" />, { route: SCOPED })

    await screen.findByText('Golf GTI')
    expect(toggle()).not.toBeChecked()
    expect(backend.callsTo(/\/catalogue\/variants$/).at(-1)?.params.get('currentOnly')).toBe('false')
    await user.click(toggle())
    await waitFor(() => expect(backend.callsTo(/\/catalogue\/variants$/).at(-1)?.params.get('currentOnly')).toBe('true'))
    expect(backend.callsTo(/\/catalogue\/variants$/).at(-1)?.params.get('mode')).toBe('record')
  })

  it('KAN-932: a link carrying the choice is honoured (current=0 in «Neuwagen»)', async () => {
    const backend = installFakeBackend(catalogueRoutes([]))

    renderWithProviders(<CatalogueBrowseGrid mode="build" />, { route: `${SCOPED}&current=0` })

    await screen.findByText('Golf GTI')
    expect(toggle()).not.toBeChecked()
    expect(backend.callsTo(/\/catalogue\/variants$/).at(-1)?.params.get('currentOnly')).toBe('false')
  })

  it('a list that fails to load marks its codes and says so, never showing them as labels', async () => {
    installFakeBackend(
      catalogueRoutes([
        { method: 'GET', match: /\/reference-data\/fuel_type$/, handler: () => status(500, { code: 'internal', message: 'boom' }) },
      ]),
    )

    renderWithProviders(<CatalogueBrowseGrid mode="build" />, { route: SCOPED })

    expect(await screen.findByText(i18n.t('catalogueBrowse.labelsLoadError.title'))).toBeInTheDocument()
    // The rows wait for the grid schema (KAN-461 PR-4d), so they may follow the alert.
    expect(await screen.findByText('⚠ petrol')).toBeInTheDocument()
    expect(screen.queryByText('petrol')).not.toBeInTheDocument()
  })

  it('a brand list that fails to load says so on the brand field', async () => {
    installFakeBackend([
      { method: 'GET', match: /\/catalogue\/brands$/, handler: () => status(500, { code: 'internal', message: 'boom' }) },
      ...catalogueRoutes([]),
    ])

    renderWithProviders(<CatalogueBrowseGrid mode="build" />)

    const brand = screen.getByRole('textbox', { name: i18n.t('catalogueBrowse.drilldown.brand') })
    await waitFor(() =>
      expect(brand).toHaveAccessibleDescription(i18n.t('catalogueBrowse.drilldown.brandsLoadError')),
    )
  })
})

// KAN-458: the catalogue offered «ist nicht» and «gleich» and never sent
// them, and answered «grösser als» with an inclusive bound. It now offers
// «gleich» / «mindestens» / «höchstens», sends each, and drops — neither
// sends nor shows — a predicate it cannot send.
describe('CatalogueBrowseGrid filters are sent as offered (KAN-458)', () => {
  function backend() {
    return installFakeBackend(catalogueRoutes([{ method: 'GET', match: /\/reference-data\//, handler: () => ({ items: [], nextCursor: null }) }]))
  }
  const route = (predicates: object[]) => `${SCOPED}&filters=${encodeURIComponent(JSON.stringify(predicates))}`
  // The page read carries the filters; «Alle Varianten» is counted by a read of the scope without them (KAN-1207).
  const pageCall = (fake: ReturnType<typeof backend>) =>
    fake.callsTo(/\/catalogue\/variants$/, 'GET').filter((c) => c.params.has('filter') || c.params.has('yearMin')).at(-1)!
  const filterButton = (count: number) => screen.getByRole('button', { name: i18n.t('common.gridToolbar.filterWithCount', { count }) })

  it('«kW mindestens 110» and «Türen = 5» reach /catalogue/variants as the registry\'s filters, with the drill-down scope (KAN-461 PR-4d)', async () => {
    const fake = backend()
    renderWithProviders(<CatalogueBrowseGrid mode="build" />, {
      route: route([
        { id: 'a', fieldId: 'kw', type: 'number', condition: 'atLeast', value: 110 },
        { id: 'b', fieldId: 'doors', type: 'number', condition: 'equals', value: 5 },
      ]),
    })

    await screen.findByText('Golf GTI')
    const call = pageCall(fake)
    expect(call.params.getAll('filter')).toEqual(['kw:atLeast:110', 'doors:equals:5'])
    expect(call.params.get('kwMin')).toBeNull()
    expect(call.params.get('brand')).toBe('Volkswagen')
    expect(call.params.get('vehicleKind')).toBe('passenger_car')
  })

  it('KAN-981: «Produktionsjahr» reaches /catalogue/variants as yearMin/yearMax', async () => {
    const fake = backend()
    renderWithProviders(<CatalogueBrowseGrid mode="build" />, {
      route: route([{ id: 'a', fieldId: 'year', type: 'number', condition: 'equals', value: 2019 }]),
    })

    await screen.findByText('Golf GTI')
    const call = pageCall(fake)
    expect(call.params.get('yearMin')).toBe('2019')
    expect(call.params.get('yearMax')).toBe('2019')
  })

  it('a saved «grösser als» is read as the «mindestens» it was always sent as', async () => {
    const fake = backend()
    renderWithProviders(<CatalogueBrowseGrid mode="build" />, {
      route: route([{ id: 'a', fieldId: 'kw', type: 'number', condition: 'greaterThan', value: 110 }]),
    })

    await screen.findByText('Golf GTI')
    expect(pageCall(fake).params.getAll('filter')).toEqual(['kw:atLeast:110'])
  })

  it('a second filter on the same field is neither sent nor counted — one filter per field', async () => {
    const fake = backend()
    renderWithProviders(<CatalogueBrowseGrid mode="build" />, {
      route: route([
        { id: 'a', fieldId: 'kw', type: 'number', condition: 'atLeast', value: 110 },
        { id: 'b', fieldId: 'kw', type: 'number', condition: 'atMost', value: 200 },
      ]),
    })

    await screen.findByText('Golf GTI')
    const call = pageCall(fake)
    expect(call.params.getAll('filter')).toEqual(['kw:atLeast:110'])
    expect(filterButton(1)).toBeInTheDocument()
  })

  // KAN-475: a saved view this grid applies in full shows as applied — its
  // legacy «grösser als» and a coded filter whose facets have not loaded
  // included — and only a view the grid narrows carries the dot.
  it('marks a saved view as changed only when the grid drops part of it', async () => {
    const user = userEvent.setup()
    const views = [
      {
        id: 'v1',
        name: 'Starke Diesel',
        snapshot: {
          filters: [
            { id: 'a', fieldId: 'kw', type: 'number', condition: 'greaterThan', value: 110 },
            { id: 'b', fieldId: 'fuelType', type: 'select', condition: 'is', value: 'diesel' },
          ],
        },
      },
      {
        id: 'v2',
        name: 'Ohne Diesel',
        // «ist nicht» is no condition the catalogue sends (`/catalogue/variants` filters one coded value per field, KAN-458/KAN-892).
        snapshot: { filters: [{ id: 'c', fieldId: 'fuelType', type: 'select', condition: 'isNot', value: 'diesel' }] },
      },
    ]
    installFakeBackend([
      { method: 'GET', match: /\/me\/preferences\/views:mdm\.catalogue\.variants$/, handler: () => ({ payload: { schemaVersion: 1, views } }) },
      ...catalogueRoutes([{ method: 'GET', match: /\/reference-data\//, handler: () => ({ items: [], nextCursor: null }) }]),
    ])
    renderWithProviders(<CatalogueBrowseGrid mode="build" />, { route: SCOPED })
    await screen.findByText('Golf GTI')
    const tab = (id: string) => document.querySelector<HTMLElement>(`[data-view-tab="${id}"]`)

    await waitFor(() => expect(tab('v1')).toBeInTheDocument())
    await user.click(tab('v1')!)
    await waitFor(() => expect(tab('v1')).toHaveAttribute('aria-pressed', 'true'))

    // ADR-102 on the line (ADR-404): an own view the grid narrowed is no tab's — neither its own nor «Alle».
    await user.click(tab('v2')!)
    await waitFor(() => expect(tab('v2')).toHaveAttribute('aria-pressed', 'false'))
    expect(tab('all')).toHaveAttribute('aria-pressed', 'false')
    expect(tab('v1')).toHaveAttribute('aria-pressed', 'false')
  })

  it('a coded «ist» is sent as the registry\'s equals and counted as an active filter', async () => {
    const fake = backend()
    renderWithProviders(<CatalogueBrowseGrid mode="build" />, {
      route: route([{ id: 'a', fieldId: 'fuelType', type: 'select', condition: 'is', value: 'diesel' }]),
    })

    await screen.findByText('Golf GTI')
    const sent = pageCall(fake).params
    expect(sent.getAll('filter')).toEqual(['fuelType:equals:diesel'])
    expect(sent.get('fuelTypeNot')).toBeNull()
    expect(filterButton(1)).toBeInTheDocument()
  })
})

// KAN-548 (ADR-112): the catalogue is a live provider query — nothing is
// asked before a brand is chosen, each page is the provider's, and the
// provider's states are alerts, never a broken grid.
describe('CatalogueBrowseGrid is a live, bounded provider query (KAN-548)', () => {
  it('asks for no variants and no facets before a brand is chosen, and says so', async () => {
    const fake = installFakeBackend(catalogueRoutes([{ method: 'GET', match: /\/reference-data\//, handler: () => ({ items: [], nextCursor: null }) }]))

    renderWithProviders(<CatalogueBrowseGrid mode="build" />, { route: '/catalogue' })

    expect(await screen.findByText(i18n.t('catalogueBrowse.needsBrand.title'))).toBeInTheDocument()
    await waitFor(() => expect(fake.callsTo(/\/catalogue\/brands$/).length).toBe(1))
    expect(fake.callsTo(/\/catalogue\/variants$/)).toHaveLength(0)
    expect(fake.callsTo(/\/catalogue\/facets$/)).toHaveLength(0)
    expect(fake.callsTo(/\/catalogue\/model-groups$/)).toHaveLength(0)
  })

  it('with a brand, the page and the model groups are asked once each, with the scope; the facets only once the filter control opens', async () => {
    const user = userEvent.setup()
    const fake = installFakeBackend(catalogueRoutes([{ method: 'GET', match: /\/reference-data\//, handler: () => ({ items: [], nextCursor: null }) }]))

    renderWithProviders(<CatalogueBrowseGrid mode="build" />, { route: `${SCOPED}&kind=light_commercial&modelGroup=104` })

    await screen.findByText('Golf GTI')
    await waitFor(() => expect(fake.callsTo(/\/catalogue\/model-groups$/).length).toBe(1))
    expect(fake.callsTo(/\/catalogue\/facets$/)).toHaveLength(0)
    await user.click(screen.getByRole('button', { name: i18n.t('common.gridToolbar.filter') }))
    await waitFor(() => expect(fake.callsTo(/\/catalogue\/facets$/).length).toBe(1))
    const variants = fake.callsTo(/\/catalogue\/variants$/, 'GET')
    expect(variants).toHaveLength(1)
    expect(variants[0].params.get('vehicleKind')).toBe('light_commercial')
    expect(variants[0].params.get('brand')).toBe('Volkswagen')
    expect(variants[0].params.get('modelGroupKey')).toBe('104')
    // KAN-917: the mode narrows the page, the facets and the model-group list alike
    expect(variants[0].params.get('mode')).toBe('build')
    expect(fake.callsTo(/\/catalogue\/facets$/)[0].params.get('brand')).toBe('Volkswagen')
    expect(fake.callsTo(/\/catalogue\/facets$/)[0].params.get('mode')).toBe('build')
    expect(fake.callsTo(/\/catalogue\/model-groups$/)).toHaveLength(1)
    expect(fake.callsTo(/\/catalogue\/model-groups$/)[0].params.get('mode')).toBe('build')
  })

  it('fetches the next provider page only after the user moved in the grid, never by itself (ADR-112 (4))', async () => {
    const pages: Record<string, unknown[]> = {
      '': Array.from({ length: 10 }, (_, i) => ({ ...VARIANT, id: `p1-${i}`, variantName: `Golf ${i}` })),
      '2': Array.from({ length: 10 }, (_, i) => ({ ...VARIANT, id: `p2-${i}`, variantName: `Golf 1${i}` })),
      '3': Array.from({ length: 7 }, (_, i) => ({ ...VARIANT, id: `p3-${i}`, variantName: `Golf 2${i}` })),
    }
    // first match wins: the paged variants route goes before the defaults
    const fake = installFakeBackend([
      {
        method: 'GET',
        match: /\/catalogue\/variants$/,
        handler: (req) => {
          const cursor = req.params.get('cursor') ?? ''
          const next = cursor === '' ? '2' : cursor === '2' ? '3' : null
          return { items: pages[cursor], nextCursor: next, total: 27, totalIsEstimate: false, browseAvailable: true, state: 'ok' }
        },
      },
      ...catalogueRoutes([{ method: 'GET', match: /\/reference-data\//, handler: () => ({ items: [], nextCursor: null }) }]),
    ])

    renderWithProviders(<CatalogueBrowseGrid mode="build" />, { route: SCOPED })

    await screen.findByText('Golf 0')
    // ten rows fit the virtualizer's window, so the kit's prefetch rule would fire at once — it must not
    await new Promise((resolve) => setTimeout(resolve, 150))
    expect(fake.callsTo(/\/catalogue\/variants$/, 'GET')).toHaveLength(1)

    fireEvent.wheel(screen.getByText('Golf 0'), { deltaY: 300 })
    await screen.findByText('Golf 10')
    expect(fake.callsTo(/\/catalogue\/variants$/, 'GET')).toHaveLength(2)
    expect(fake.callsTo(/\/catalogue\/variants$/, 'GET')[1].params.get('cursor')).toBe('2')
    // one movement, one page: the third page waits for the next movement
    await new Promise((resolve) => setTimeout(resolve, 150))
    expect(fake.callsTo(/\/catalogue\/variants$/, 'GET')).toHaveLength(2)
  })

  it('the facets of the next brand wait for the filter control to be opened again', async () => {
    const user = userEvent.setup()
    const fake = installFakeBackend(catalogueRoutes([{ method: 'GET', match: /\/reference-data\//, handler: () => ({ items: [], nextCursor: null }) }]))

    renderWithProviders(<CatalogueBrowseGrid mode="build" />, { route: SCOPED })
    await screen.findByText('Golf GTI')
    const control = () => screen.getByRole('button', { name: i18n.t('common.gridToolbar.filter') })
    control().focus()
    await new Promise((resolve) => setTimeout(resolve, 100))
    expect(fake.callsTo(/\/catalogue\/facets$/)).toHaveLength(0)
    await user.click(control())
    await waitFor(() => expect(fake.callsTo(/\/catalogue\/facets$/).length).toBe(1))
    await user.keyboard('{Escape}')

    await user.click(screen.getByRole('textbox', { name: i18n.t('catalogueBrowse.drilldown.brand') }))
    await user.click(await screen.findByRole('option', { name: 'Audi' }))
    await waitFor(() => expect(fake.callsTo(/\/catalogue\/variants$/).some((c) => c.params.get('brand') === 'Audi')).toBe(true))
    await new Promise((resolve) => setTimeout(resolve, 150))
    expect(fake.callsTo(/\/catalogue\/facets$/).map((c) => c.params.get('brand'))).toEqual(['Volkswagen'])

    await user.click(control())
    await waitFor(() => expect(fake.callsTo(/\/catalogue\/facets$/).map((c) => c.params.get('brand'))).toEqual(['Volkswagen', 'Audi']))
  })

  it('coming back to a scope whose filters were opened earlier costs no facet request until the control is clicked again', async () => {
    // the test client keeps no cache (gcTime 0), so a query that re-enables refetches at once — the
    // very refetch a stale production cache would make after five minutes
    const user = userEvent.setup()
    const fake = installFakeBackend(catalogueRoutes([{ method: 'GET', match: /\/reference-data\//, handler: () => ({ items: [], nextCursor: null }) }]))

    renderWithProviders(<CatalogueBrowseGrid mode="build" />, { route: SCOPED })
    await screen.findByText('Golf GTI')
    const control = () => screen.getByRole('button', { name: i18n.t('common.gridToolbar.filter') })
    await user.click(control())
    await waitFor(() => expect(fake.callsTo(/\/catalogue\/facets$/).length).toBe(1))
    await user.keyboard('{Escape}')

    const pickBrand = async (name: string) => {
      await user.click(screen.getByRole('textbox', { name: i18n.t('catalogueBrowse.drilldown.brand') }))
      await user.click(await screen.findByRole('option', { name }))
      await waitFor(() => expect(fake.callsTo(/\/catalogue\/variants$/).some((c) => c.params.get('brand') === name)).toBe(true))
    }
    await pickBrand('Audi')
    await pickBrand('Volkswagen')
    await new Promise((resolve) => setTimeout(resolve, 150))
    expect(fake.callsTo(/\/catalogue\/facets$/).map((c) => c.params.get('brand'))).toEqual(['Volkswagen'])

    await user.click(control())
    await waitFor(() => expect(fake.callsTo(/\/catalogue\/facets$/).map((c) => c.params.get('brand'))).toEqual(['Volkswagen', 'Volkswagen']))
  })

  it('a movement in one brand does not fetch the next page of the brand chosen after it', async () => {
    const user = userEvent.setup()
    const fake = installFakeBackend([
      {
        method: 'GET',
        match: /\/catalogue\/variants$/,
        handler: (req) =>
          req.params.get('brand') === 'Audi'
            ? { items: Array.from({ length: 10 }, (_, i) => ({ ...VARIANT, id: `a-${req.params.get('cursor') ?? '1'}-${i}`, variantName: `A3 p${req.params.get('cursor') ?? '1'} ${i}` })), nextCursor: req.params.get('cursor') ? null : '2', total: 12, totalIsEstimate: false, browseAvailable: true, state: 'ok' }
            : PAGE(),
      },
      ...catalogueRoutes([{ method: 'GET', match: /\/reference-data\//, handler: () => ({ items: [], nextCursor: null }) }]),
    ])

    renderWithProviders(<CatalogueBrowseGrid mode="build" />, { route: SCOPED })
    await screen.findByText('Golf GTI')
    fireEvent.wheel(screen.getByText('Golf GTI'), { deltaY: 300 }) // a movement that loads nothing: Volkswagen has one page

    await user.click(screen.getByRole('textbox', { name: i18n.t('catalogueBrowse.drilldown.brand') }))
    await user.click(await screen.findByRole('option', { name: 'Audi' }))
    await screen.findByText('A3 p1 0')
    await new Promise((resolve) => setTimeout(resolve, 150))
    const audi = fake.callsTo(/\/catalogue\/variants$/, 'GET').filter((c) => c.params.get('brand') === 'Audi')
    expect(audi.map((c) => c.params.get('cursor'))).toEqual([null])
  })

  it.each([
    ['notConfigured', 'catalogueBrowse.notConfigured.title'],
    // KAN-767: without a refusal naming an ungranted option the title is the neutral one (Anto, 2026-11-19).
    ['notInContract', 'catalogueBrowse.notInContract.refusedTitle'],
    ['unavailable', 'catalogueBrowse.unavailable.title'],
  ])('the provider state %s is an alert, never a broken grid', async (state, titleKey) => {
    installFakeBackend([
      { method: 'GET', match: /\/catalogue\/brands$/, handler: () => ({ items: [], state }) },
      { method: 'GET', match: /\/catalogue\/model-groups$/, handler: () => ({ items: [], state }) },
      { method: 'GET', match: /\/catalogue\/facets$/, handler: () => ({ browseAvailable: false, state, coded: {}, numeric: {} }) },
      { method: 'GET', match: /\/catalogue\/variants$/, handler: () => ({ items: [], nextCursor: null, total: null, totalIsEstimate: false, browseAvailable: false, state }) },
      { method: 'GET', match: /\/reference-data\//, handler: () => ({ items: [], nextCursor: null }) },
    ])

    renderWithProviders(<CatalogueBrowseGrid mode="build" />, { route: SCOPED })

    expect(await screen.findByTestId(`catalogue-state-${state}`)).toHaveTextContent(i18n.t(titleKey))
    expect(screen.queryByText(i18n.t('catalogueBrowse.loadError'))).not.toBeInTheDocument()
  })
})

// KAN-767: a `notInContract` answer says which query was refused; it names a
// licence option only when the answer carries one (the probe recorded it as
// not granted), and then keeps «Katalog nicht im Vertrag»; a refusal with no
// known option gets the neutral title (Anto, 2026-11-19).
describe('CatalogueBrowseGrid names the refused query (KAN-767)', () => {
  function refusedOn(refusal: { operation: string; licenceOption: string | null }, brandsRefused = false) {
    installFakeBackend([
      {
        method: 'GET',
        match: /\/catalogue\/brands$/,
        handler: () => (brandsRefused ? { items: [], state: 'notInContract', refusal } : BRANDS),
      },
      { method: 'GET', match: /\/catalogue\/model-groups$/, handler: () => MODEL_GROUPS },
      { method: 'GET', match: /\/catalogue\/facets$/, handler: () => FACETS },
      {
        method: 'GET',
        match: /\/catalogue\/variants$/,
        handler: () => ({
          items: [], nextCursor: null, total: null, totalIsEstimate: false, browseAvailable: false, state: 'notInContract', refusal,
        }),
      },
      { method: 'GET', match: /\/reference-data\//, handler: () => ({ items: [], nextCursor: null }) },
    ])
  }

  it('a refused brand-tree fetch names the brand catalogue, with the neutral title (KAN-892)', async () => {
    refusedOn({ operation: 'catalogueTree', licenceOption: null })

    renderWithProviders(<CatalogueBrowseGrid mode="build" />, { route: SCOPED })

    const alert = await screen.findByTestId('catalogue-state-notInContract')
    expect(i18n.t('catalogueBrowse.notInContract.operation.catalogueTree')).toBe('Markenkatalog')
    expect(alert).toHaveTextContent(
      i18n.t('catalogueBrowse.notInContract.bodyRefused', { operation: 'Markenkatalog' }),
    )
    expect(alert).toHaveTextContent(i18n.t('catalogueBrowse.notInContract.refusedTitle'))
  })

  it('a refused variants page names the variants query, the neutral title and no licence option', async () => {
    refusedOn({ operation: 'variants', licenceOption: null })

    renderWithProviders(<CatalogueBrowseGrid mode="build" />, { route: SCOPED })

    const alert = await screen.findByTestId('catalogue-state-notInContract')
    expect(alert).toHaveTextContent(i18n.t('catalogueBrowse.notInContract.refusedTitle'))
    expect(alert).toHaveTextContent(
      i18n.t('catalogueBrowse.notInContract.bodyRefused', { operation: i18n.t('catalogueBrowse.notInContract.operation.variants') }),
    )
    expect(alert).not.toHaveTextContent('ident_basis')
    expect(alert).not.toHaveTextContent(i18n.t('catalogueBrowse.notInContract.title'))
  })

  it('an ungranted option keeps the contract title and names the option and the query', async () => {
    refusedOn({ operation: 'variants', licenceOption: 'ident_basis' })

    renderWithProviders(<CatalogueBrowseGrid mode="build" />, { route: SCOPED })

    const alert = await screen.findByTestId('catalogue-state-notInContract')
    expect(alert).toHaveTextContent(i18n.t('catalogueBrowse.notInContract.title'))
    expect(alert).toHaveTextContent(
      i18n.t('catalogueBrowse.notInContract.bodyOption', {
        operation: i18n.t('catalogueBrowse.notInContract.operation.variants'),
        option: 'ident_basis',
      }),
    )
  })

  it('a refused brand list, before any brand is chosen, names the brands query in French', async () => {
    await i18n.changeLanguage('fr')
    refusedOn({ operation: 'brands', licenceOption: null }, true)

    renderWithProviders(<CatalogueBrowseGrid mode="build" />, { route: '/catalogue' })

    const alert = await screen.findByTestId('catalogue-state-notInContract')
    expect(alert).toHaveTextContent(i18n.t('catalogueBrowse.notInContract.refusedTitle'))
    expect(alert).toHaveTextContent(
      i18n.t('catalogueBrowse.notInContract.bodyRefused', { operation: i18n.t('catalogueBrowse.notInContract.operation.brands') }),
    )
    expect(alert).toHaveTextContent('Marques')
    expect(alert).not.toHaveTextContent('ident_basis')
  })
})

// KAN-768: the empty grid under a provider state alert never claims the
// provider holds no variant — the provider was not asked, refused, or could
// not be reached. Only an `ok` answer with no rows says so.
describe('CatalogueBrowseGrid empty state follows the provider state (KAN-768)', () => {
  function answering(state: string) {
    const available = state === 'ok'
    installFakeBackend([
      { method: 'GET', match: /\/catalogue\/brands$/, handler: () => BRANDS },
      { method: 'GET', match: /\/catalogue\/model-groups$/, handler: () => MODEL_GROUPS },
      { method: 'GET', match: /\/catalogue\/facets$/, handler: () => ({ ...FACETS, browseAvailable: available, state }) },
      {
        method: 'GET',
        match: /\/catalogue\/variants$/,
        handler: () => ({
          items: [], nextCursor: null, total: available ? 0 : null, totalIsEstimate: false, browseAvailable: available, state,
          ...(state === 'notInContract' ? { refusal: { operation: 'variants', licenceOption: null } } : {}),
        }),
      },
      { method: 'GET', match: /\/reference-data\//, handler: () => ({ items: [], nextCursor: null }) },
    ])
  }

  it.each([['notInContract'], ['unavailable'], ['notConfigured']])(
    'under %s the grid defers to the alert and never says the provider holds no variant',
    async (state) => {
      answering(state)

      // A model group is chosen as well: the grid then counts as filtered, and its
      // «Keine Variante entspricht diesen Filtern» would be just as false.
      for (const route of [SCOPED, `${SCOPED}&modelGroup=104`]) {
        const { unmount } = renderWithProviders(<CatalogueBrowseGrid mode="build" />, { route })

        await screen.findByTestId(`catalogue-state-${state}`)
        expect(await screen.findByText(i18n.t('catalogueBrowse.providerEmptyState.title'))).toBeInTheDocument()
        expect(screen.getByText(i18n.t('catalogueBrowse.providerEmptyState.description'))).toBeInTheDocument()
        expect(screen.queryByText(i18n.t('catalogueBrowse.emptyState.description'))).not.toBeInTheDocument()
        expect(screen.queryByText(i18n.t('catalogueBrowse.emptyState.title'))).not.toBeInTheDocument()
        expect(screen.queryByText(i18n.t('catalogueBrowse.emptyFilteredState.description'))).not.toBeInTheDocument()
        unmount()
      }
    },
  )

  // «Gebrauchtwagen»: the page is not narrowed, so «the provider lists none» is true
  // (an empty «Neuwagen» page says what the mode leaves out — KAN-917, above).
  it('an ok answer with no rows keeps «Der Anbieter führt keine Variante für diese Auswahl»', async () => {
    answering('ok')

    renderWithProviders(<CatalogueBrowseGrid mode="record" />, { route: SCOPED })

    expect(await screen.findByText('Der Anbieter führt keine Variante für diese Auswahl.')).toBeInTheDocument()
    expect(screen.getByText(i18n.t('catalogueBrowse.emptyState.title'))).toBeInTheDocument()
    expect(screen.queryByText(i18n.t('catalogueBrowse.providerEmptyState.title'))).not.toBeInTheDocument()
  })
})

describe('CatalogueBrowseGrid rows (KAN-917)', () => {
  it('shows body, gearbox and doors by default and no «0» for a missing production year', async () => {
    installFakeBackend([
      { method: 'GET', match: /\/catalogue\/brands$/, handler: () => BRANDS },
      { method: 'GET', match: /\/catalogue\/model-groups$/, handler: () => MODEL_GROUPS },
      { method: 'GET', match: /\/catalogue\/facets$/, handler: () => FACETS },
      {
        method: 'GET',
        match: /\/catalogue\/variants$/,
        handler: () => ({ ...PAGE(), items: [{ ...VARIANT, modelYearFrom: 0, spec: { ...VARIANT.spec, doors: 3 } }] }),
      },
      { method: 'GET', match: /\/reference-data\//, handler: () => ({ items: [], nextCursor: null }) },
    ])

    renderWithProviders(<CatalogueBrowseGrid mode="record" />, { route: SCOPED })

    await screen.findByText('Golf GTI')
    for (const column of ['bodyStyle', 'transmission', 'doors']) {
      expect(screen.getByText(i18n.t(`catalogueBrowse.columns.${column}`))).toBeInTheDocument()
    }
    for (const column of ['trim', 'basePrice']) {
      expect(screen.queryByText(i18n.t(`catalogueBrowse.columns.${column}`))).not.toBeInTheDocument()
    }
    expect(screen.getByText('3')).toBeInTheDocument()
    expect(screen.queryByText('0')).not.toBeInTheDocument()
  })
})

// KAN-981 (Anto, 2026-12-04): model → generation → filters. The model-group
// list names each model once; its generations are chips with «Alle»; the
// page reads the whole model or one generation.
describe('CatalogueBrowseGrid drills down model → generation (KAN-981)', () => {
  const GENERATIONS = {
    items: [
      { key: '105001', name: 'Prüfling Limousine (2014-2020)', model: 'Prüfling Limousine', modelSearch: null, productionYearFrom: 2014, productionYearTo: 2020 },
      { key: '105002', name: 'Prüfling Limousine (2020-)', model: 'Prüfling Limousine', modelSearch: null, productionYearFrom: 2020, productionYearTo: null },
      { key: '105003', name: 'Muster Avant (1994-1995)', model: 'Muster Avant', modelSearch: null, productionYearFrom: 1994, productionYearTo: 1995 },
    ],
    state: 'ok',
  }
  const routes = () =>
    installFakeBackend([
      { method: 'GET', match: /\/catalogue\/model-groups$/, handler: () => GENERATIONS },
      ...catalogueRoutes([]),
    ])
  const modelField = () => screen.getByRole('textbox', { name: i18n.t('catalogueBrowse.drilldown.modelGroup') })
  const lastPage = (fake: ReturnType<typeof installFakeBackend>) => fake.callsTo(/\/catalogue\/variants$/).at(-1)!.params

  it("lists each model once, in the server's order (ADR-190), however many generations it has", async () => {
    routes()
    const user = userEvent.setup()
    renderWithProviders(<CatalogueBrowseGrid mode="record" />, { route: SCOPED })

    await screen.findByText('Golf GTI')
    await user.click(modelField())
    const options = await screen.findAllByRole('option')
    // the server sorts by ADR-190's collation; the list keeps its order (here not alphabetical, to show it)
    expect(options.map((o) => o.textContent)).toEqual(['Prüfling Limousine', 'Muster Avant'])
    expect(screen.queryByTestId('catalogue-generations')).not.toBeInTheDocument()
  })

  it('a chosen model reads every generation, shows them as chips, and a chip narrows to one', async () => {
    const fake = routes()
    const user = userEvent.setup()
    renderWithProviders(<CatalogueBrowseGrid mode="record" />, { route: SCOPED })

    await screen.findByText('Golf GTI')
    await user.click(modelField())
    await user.click(await screen.findByRole('option', { name: 'Prüfling Limousine' }))

    await waitFor(() => expect(lastPage(fake).get('model')).toBe('Prüfling Limousine'))
    expect(lastPage(fake).get('modelGroupKey')).toBeNull()
    const chips = within(screen.getByTestId('catalogue-generations'))
    const all = chips.getByRole('radio', { name: i18n.t('catalogueBrowse.drilldown.allGenerations') })
    expect(all).toBeChecked()
    expect(chips.getAllByRole('radio')).toHaveLength(3) // «Alle» and the model's two generations, not the other model's
    expect(chips.getByRole('radio', { name: '2014–2020' })).toBeInTheDocument()

    await user.click(chips.getByRole('radio', { name: '2020–' }))
    await waitFor(() => expect(lastPage(fake).get('modelGroupKey')).toBe('105002'))
    expect(lastPage(fake).get('model')).toBe('Prüfling Limousine')

    await user.click(chips.getByRole('radio', { name: i18n.t('catalogueBrowse.drilldown.allGenerations') }))
    await waitFor(() => expect(lastPage(fake).get('modelGroupKey')).toBeNull())
    expect(lastPage(fake).get('model')).toBe('Prüfling Limousine')
  })

  it('a link naming a generation alone shows its model and that chip chosen', async () => {
    const fake = routes()
    renderWithProviders(<CatalogueBrowseGrid mode="record" />, { route: `${SCOPED}&modelGroup=105001` })

    await waitFor(() => expect(modelField()).toHaveValue('Prüfling Limousine'))
    expect(within(screen.getByTestId('catalogue-generations')).getByRole('radio', { name: '2014–2020' })).toBeChecked()
    await waitFor(() => expect(lastPage(fake).get('modelGroupKey')).toBe('105001'))
  })

  it('a model the list no longer offers is let go, never kept as the scope', async () => {
    const fake = routes()
    renderWithProviders(<CatalogueBrowseGrid mode="record" />, { route: `${SCOPED}&model=Ausgelaufen` })

    await waitFor(() => expect(lastPage(fake).get('model')).toBeNull())
    expect(modelField()).toHaveValue('')
    expect(screen.queryByTestId('catalogue-generations')).not.toBeInTheDocument()
  })

  it('the chips read in every UI language', async () => {
    routes()
    for (const lang of ['fr', 'it', 'en']) {
      await i18n.changeLanguage(lang)
      const { unmount } = renderWithProviders(<CatalogueBrowseGrid mode="record" />, { route: `${SCOPED}&model=Muster%20Avant` })
      const chips = within(await screen.findByTestId('catalogue-generations'))
      expect(chips.getByRole('radio', { name: i18n.t('catalogueBrowse.drilldown.allGenerations') })).toBeChecked()
      expect(i18n.t('catalogueBrowse.drilldown.allGenerations')).not.toBe(i18n.t('catalogueBrowse.drilldown.allGenerations', { lng: 'de' }))
      unmount()
    }
  })
})

// KAN-1004 (KAN-919's rule): the row's selection checkbox names the car with
// each part once — a variant named after its model reads «Volkswagen Golf GTI»,
// never «Volkswagen Golf Golf GTI». It is what a screen reader says.
describe('CatalogueBrowseGrid — the row label names the model once (KAN-1004)', () => {
  it('the selection checkbox of a variant named after its model', async () => {
    installFakeBackend([
      { method: 'GET', match: /\/catalogue\/brands$/, handler: () => BRANDS },
      { method: 'GET', match: /\/catalogue\/model-groups$/, handler: () => MODEL_GROUPS },
      { method: 'GET', match: /\/catalogue\/facets$/, handler: () => FACETS },
      { method: 'GET', match: /\/catalogue\/variants$/, handler: () => PAGE() },
      { method: 'GET', match: /\/reference-data\//, handler: () => ({ items: [], nextCursor: null }) },
    ])

    renderWithProviders(<CatalogueBrowseGrid mode="build" />, { route: SCOPED })

    const expected = i18n.t('common.selectRowLabel', { label: 'Volkswagen Golf GTI' })
    expect(await screen.findByRole('checkbox', { name: expected })).toBeInTheDocument()
    expect(screen.queryByRole('checkbox', { name: /Golf Golf/ })).not.toBeInTheDocument()
  })
})

// KAN-1107: a saved view's sort and filters both reach the URL, over a sort it already held.
describe('CatalogueBrowseGrid — applying a saved view (KAN-1107)', () => {
  it('puts both the view’s sort and its filters into the URL', async () => {
    const predicate: FilterPredicate = { id: 'p1', fieldId: 'kw', type: 'number', condition: 'gte', value: 100 }
    seedSavedView('mdm.catalogue.variants', { id: 'v1', name: 'Stark', snapshot: { sort: [{ field: 'kw', direction: 'desc' }], filters: [predicate] } })
    installFakeBackend([
      { method: 'GET', match: /\/catalogue\/brands$/, handler: () => BRANDS },
      { method: 'GET', match: /\/catalogue\/model-groups$/, handler: () => MODEL_GROUPS },
      { method: 'GET', match: /\/catalogue\/facets$/, handler: () => FACETS },
      { method: 'GET', match: /\/catalogue\/variants$/, handler: () => PAGE() },
      { method: 'GET', match: /\/reference-data\//, handler: () => ({ items: [], nextCursor: null }) },
    ])
    renderWithProviders(
      <>
        <SavedViewUrlProbe />
        <CatalogueBrowseGrid mode="build" />
      </>,
      { route: `${SCOPED}&sort=doors:asc` },
    )

    await applySavedView(userEvent.setup(), i18n.t('catalogueBrowse.allVariantsView'), 'Stark')
    await expectViewInUrl('kw:desc', [predicate])
  })
})

// KAN-461 PR-4d: the catalogue grid on the list-query layer — which headers sort and the
// default columns are the served schema's (`GET /catalogue/variants/grid-schema`).
describe('CatalogueBrowseGrid — the served schema is the column registry (KAN-461 PR-4d)', () => {
  const headers = () => screen.getAllByRole('columnheader').filter((h) => (h.textContent ?? '') !== '')
  const variantCalls = (fake: ReturnType<typeof installFakeBackend>) => fake.callsTo(/\/catalogue\/variants$/, 'GET')

  it('every column but the trim and the CO₂ sorts on the server', async () => {
    window.localStorage.setItem(
      mirrorKey('dms.preferences.grid.mdm.catalogue.variants'),
      JSON.stringify({ schemaVersion: 1, sort: [], columnLayout: { order: [], hidden: [], widths: {}, pinnedLeft: [] } }),
    )
    installFakeBackend(catalogueRoutes([]))
    renderWithProviders(<CatalogueBrowseGrid mode="build" />, { route: SCOPED })
    await screen.findByText('Golf GTI')

    const unsorted = headers().filter((h) => !h.hasAttribute('aria-sort')).map((h) => h.textContent)
    expect(unsorted.sort()).toEqual([i18n.t('catalogueBrowse.columns.co2Gkm'), i18n.t('catalogueBrowse.columns.trim')].sort())
    expect(headers().map((h) => h.textContent)).toContain(i18n.t('catalogueBrowse.columns.weightEmptyKg'))
  })

  it('clicking «PS» sends the sort the stored tree could not take before', async () => {
    const fake = installFakeBackend(catalogueRoutes([]))
    renderWithProviders(<CatalogueBrowseGrid mode="build" />, { route: SCOPED })
    await screen.findByText('Golf GTI')

    await userEvent.click(headers().find((h) => h.textContent === i18n.t('catalogueBrowse.columns.ps'))!)

    await waitFor(() => expect(variantCalls(fake).at(-1)?.params.get('sort')).toBe('ps:asc'))
  })

  it('a stored sort on a column that does not sort is not sent', async () => {
    const fake = installFakeBackend(catalogueRoutes([]))
    renderWithProviders(<CatalogueBrowseGrid mode="build" />, { route: `${SCOPED}&sort=co2Gkm:asc` })
    await screen.findByText('Golf GTI')

    expect(variantCalls(fake).length).toBeGreaterThan(0)
    expect(variantCalls(fake).every((c) => c.params.get('sort') === null)).toBe(true)
  })
})
