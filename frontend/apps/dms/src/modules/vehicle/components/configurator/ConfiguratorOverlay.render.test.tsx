// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useOverlay } from '@nexotec/ui-kit'
import i18n from '../../../../i18n'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { detailsPresent } from '../../test/catalogueDetails'
import { installFakeBackend, status, type FakeBackend, type FakeRoute } from '../../../../test/fakeBackend'
import { ConfiguratorOverlay } from './ConfiguratorOverlay'
import { CODED_REFERENCE_ROUTES, PICKED_CODED_VALUES, pickCodedFields } from '../../test/configuratorFixtures'
import { CODED_FIELDS } from '../../configurationOptions'

// C-C (KAN-41) exit criteria 1/2/3/6. The identification waterfall is
// C-D; here Phase 1 offers browse + "configure manually" + a VIN box.

// jsdom has no layout → TanStack Virtual renders zero rows. Mock it so the
// embedded catalogue grid actually shows its rows.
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

const CATALOGUE_OPTION = {
  id: 'opt-1',
  optionCode: 'NAV',
  description: 'Navigation Pro',
  optionGroup: null,
  price: '1800.00',
  isIncluded: false,
  isPackage: false,
  equipmentFeatures: [],
}

const CATALOGUE_COLOUR = {
  colourCode: 'RED',
  description: 'Rosso competizione',
  colourType: 'exterior',
  price: '1100.00',
}

const CATALOGUE_TYRE_SPEC = {
  axle: 'front',
  size: '225/45 R18',
  loadIndex: '95',
  speedRating: 'Y',
  remark: 'nur mit Leichtmetallfelgen',
  season: 'summer',
}

const CATALOGUE_IMAGE = {
  imageKey: 'v1-front.jpg',
  bildTyp: 'S',
  bildArt: 'A',
  sequence: 0,
  imageUrl: 'https://images.autoi.ch/img/v1-front.jpg',
}

interface Ctx {
  backend: FakeBackend
  posted: () => Record<string, unknown>[]
  postedOptions: () => Record<string, unknown>[]
}

function install(over: FakeRoute[] = []): Ctx {
  const posted: Record<string, unknown>[] = []
  const postedOptions: Record<string, unknown>[] = []
  let version = 1
  const configBody = (b: Record<string, unknown>) => ({
    id: 'cfg-1',
    tenantId: 't1',
    source: b.source,
    mode: b.mode,
    catalogueMatchStatus: b.source === 'provider' ? 'matched' : 'unverified',
    matchMethod: b.matchMethod,
    catalogueVariantId: b.catalogueVariantId ?? null,
    catalogueVariantLabel: null,
    vehicleId: null,
    vehicleLabel: null,
    vin: b.vin ?? null,
    stammnummer: null,
    typeApprovalNumber: null,
    firstRegistrationDate: b.firstRegistrationDate ?? null,
    licencePlate: null,
    mileageKm: b.mileageKm ?? null,
    brandDisplayName: b.brandDisplayName ?? 'Volkswagen',
    modelGroupName: b.modelGroupName ?? 'Golf',
    variantName: b.variantName ?? 'Golf GTI',
    vehicleKind: null,
    fuelType: null,
    bodyStyle: null,
    drivetrain: null,
    transmission: null,
    exteriorColour: null,
    interiorColour: null,
    exteriorColourSurcharge: null,
    interiorColourSurcharge: null,
    wheels: null,
    wheelsSurcharge: null,
    spec: (b.spec as Record<string, unknown>) ?? {},
    overriddenFields: [],
    options: [],
    notes: null,
    createdAt: '2026-01-01T00:00:00Z',
    updatedAt: '2026-01-01T00:00:00Z',
  })
  const routes: FakeRoute[] = [
    // First match wins — declared before the defaults below so a test's
    // own route (e.g. a simulated failure) actually shadows one.
    ...over,
    // KAN-548: the embedded catalogue grid is a live provider query — brands
    // per vehicle kind, then a page of variants once a brand is chosen.
    { method: 'GET', match: /\/catalogue\/brands$/, handler: () => ({ items: [{ name: 'Volkswagen', brandNr: '2', models: ['Golf'] }], state: 'ok' }) },
    { method: 'GET', match: /\/catalogue\/model-groups$/, handler: () => ({ items: [], state: 'ok' }) },
    {
      method: 'GET',
      match: /\/catalogue\/facets$/,
      handler: () => ({ browseAvailable: true, state: 'ok', coded: {}, numeric: {} }),
    },
    {
      method: 'GET',
      match: /\/catalogue\/variants$/,
      handler: () => ({ items: [VARIANT], nextCursor: null, total: 1, totalIsEstimate: false, browseAvailable: true, state: 'ok' }),
    },
    {
      method: 'GET',
      match: /\/catalogue\/variants\/v1\/specification$/,
      handler: () => ({
        hasCatalogueMatch: true,
        hasProviderConnection: true,
        packagesAvailable: true,
        imagesAvailable: true,
        details: detailsPresent,
        dealerCanUploadImages: false,
        options: [CATALOGUE_OPTION],
        colours: [CATALOGUE_COLOUR],
        tyreSpecs: [CATALOGUE_TYRE_SPEC],
        images: [CATALOGUE_IMAGE],
        optionRelations: [],
      }),
    },
    ...CODED_REFERENCE_ROUTES,
    { method: 'GET', match: /\/reference-data\//, handler: () => ({ items: [], nextCursor: null }) },
    {
      method: 'POST',
      match: /\/configurations$/,
      handler: (req) => {
        posted.push(req.body as Record<string, unknown>)
        version = 1
        return { __status: 201, body: { ...configBody(req.body as Record<string, unknown>), version } }
      },
    },
    {
      method: 'PATCH',
      match: /\/configurations\/cfg-1$/,
      handler: (req) => {
        posted.push(req.body as Record<string, unknown>)
        version += 1
        return { ...configBody(req.body as Record<string, unknown>), version }
      },
    },
    {
      method: 'PATCH',
      match: /\/configurations\/cfg-1\/options$/,
      handler: (req) => {
        postedOptions.push(req.body as Record<string, unknown>)
        version += 1
        return { ...configBody({}), version }
      },
    },
  ]
  const backend = installFakeBackend(routes)
  return { backend, posted: () => posted, postedOptions: () => postedOptions }
}

/** A minimal host: an input whose value must survive, plus a button that
 * pushes the overlay onto the stack (the real hosts in C-F do this). */
function Host({ onCommitted, allowManual }: { onCommitted: (c: unknown) => void; allowManual?: boolean }) {
  const overlay = useOverlay()
  return (
    <div>
      <input aria-label="host draft" />
      <button
        type="button"
        onClick={() =>
          overlay.push({
            key: 'cfg',
            content: (
              <ConfiguratorOverlay
                initialMode="build"
                allowManual={allowManual}
                onCommitted={(c) => onCommitted(c)}
                onClose={() => overlay.pop()}
              />
            ),
          })
        }
      >
        open configurator
      </button>
    </div>
  )
}

async function openOverlay(user: ReturnType<typeof userEvent.setup>) {
  await user.click(await screen.findByRole('button', { name: 'open configurator' }))
  return screen.findByText(i18n.t('configurator.find.title'))
}

/** The catalogue grid shows variants only once a brand is chosen
 * (KAN-548): pick Volkswagen in the embedded grid, then the Golf GTI row. The
 * option is found inside the dialog only because `renderWithProviders` mounts
 * Mantine with `env="test"`, which turns portals off; in the app the dropdown
 * is portalled and paints above the overlay (KAN-594, the ui-kit's
 * `Overlay.portalLayers` test guards that). */
async function pickGolfGti(user: ReturnType<typeof userEvent.setup>, container: HTMLElement) {
  await user.click(await within(container).findByRole('textbox', { name: i18n.t('catalogueBrowse.drilldown.brand') }))
  await user.click(await within(container).findByRole('option', { name: 'Volkswagen' }))
  await user.click(await within(container).findByText('Golf GTI'))
}

describe('ConfiguratorOverlay', () => {
  it('opens on top of a host and keeps the host input mounted (ADR-059)', async () => {
    const user = userEvent.setup()
    install()
    const onCommitted = vi.fn()
    renderWithProviders(<Host onCommitted={onCommitted} />)

    await user.type(screen.getByLabelText('host draft'), 'half-typed offer')
    await openOverlay(user)

    // host input still in the DOM with its value
    expect(screen.getByLabelText<HTMLInputElement>('host draft').value).toBe('half-typed offer')

    // Escape closes the overlay, host survives
    await user.keyboard('{Escape}')
    await waitFor(() => expect(screen.queryByText(i18n.t('configurator.find.title'))).not.toBeInTheDocument())
    expect(screen.getByLabelText<HTMLInputElement>('host draft').value).toBe('half-typed offer')
  })

  it('manual configuration → a valid configuration with no catalogue variant', async () => {
    const user = userEvent.setup()
    const ctx = install()
    const onCommitted = vi.fn()
    renderWithProviders(<Host onCommitted={onCommitted} />)
    await openOverlay(user)

    await user.click(screen.getByRole('button', { name: i18n.t('configurator.find.manual') }))
    // Phase 2 — specification section
    await screen.findByText(i18n.t('configurator.spec.groups.powertrain'))

    // Anto, 2026-10-12 — nothing is sent until all five coded fields are
    // picked: the API refuses a manual create without them.
    await user.click(screen.getByRole('button', { name: i18n.t('configurator.saveNew') }))
    // KAN-1208: the process bar names them in red, as an alert.
    expect(await within(document.querySelector<HTMLElement>('[data-process-bar]')!).findByRole('alert')).toHaveTextContent(
      i18n.t('configurator.processBar.missing', { fields: CODED_FIELDS.map((f) => i18n.t(f.labelKey)).join(', ') }),
    )
    expect(ctx.posted()).toHaveLength(0)

    await pickCodedFields()
    await user.click(screen.getByRole('button', { name: i18n.t('configurator.saveNew') }))

    await waitFor(() => expect(ctx.posted().length).toBe(1))
    const body = ctx.posted()[0]
    expect(body.source).toBe('manual')
    expect(body.matchMethod).toBe('manual')
    expect(body.catalogueVariantId).toBeNull()
    expect(body).toMatchObject(PICKED_CODED_VALUES)
    await waitFor(() => expect(onCommitted).toHaveBeenCalled())
  })

  it('KAN-862 — a host that takes only an identified car offers no manual configuration', async () => {
    const user = userEvent.setup()
    install()
    renderWithProviders(<Host onCommitted={vi.fn()} allowManual={false} />)
    await openOverlay(user)

    expect(screen.queryByRole('button', { name: i18n.t('configurator.find.manual') })).not.toBeInTheDocument()
    // Identification and the catalogue stay.
    expect(screen.getByText(i18n.t('configurator.find.browse'))).toBeInTheDocument()
  })

  it('mode drives the record-only prompts (mileage + first registration)', async () => {
    const user = userEvent.setup()
    install()
    renderWithProviders(<Host onCommitted={vi.fn()} />)
    await openOverlay(user)

    // build (default): no record-only prompts after entering phase 2
    await user.click(screen.getByRole('button', { name: i18n.t('configurator.find.manual') }))
    await screen.findByText(i18n.t('configurator.spec.groups.powertrain'))
    expect(screen.queryByLabelText(i18n.t('configurator.summary.mileage'))).not.toBeInTheDocument()

    // back, switch to record, manual again
    await user.click(screen.getByRole('button', { name: i18n.t('configurator.configure.back') }))
    await user.click(screen.getByRole('radio', { name: i18n.t('configurator.mode.record') }))
    await user.click(screen.getByRole('button', { name: i18n.t('configurator.find.manual') }))
    await screen.findByText(i18n.t('configurator.spec.groups.powertrain'))
    expect(screen.getByLabelText(i18n.t('configurator.summary.mileage'))).toBeInTheDocument()
    expect(screen.getByLabelText(i18n.t('configurator.summary.firstRegistration'))).toBeInTheDocument()
  })

  it('picking a catalogue variant carries it into the configuration', async () => {
    const user = userEvent.setup()
    const ctx = install()
    renderWithProviders(<Host onCommitted={vi.fn()} />)
    await openOverlay(user)

    // the embedded browse grid renders its one row (virtualizer mocked)
    const overlayEl = screen.getByRole('dialog')
    await pickGolfGti(user, overlayEl)

    await screen.findByText(i18n.t('configurator.spec.groups.powertrain'))
    await user.click(screen.getByRole('button', { name: i18n.t('configurator.saveNew') }))

    await waitFor(() => expect(ctx.posted().length).toBe(1))
    expect(ctx.posted()[0].source).toBe('provider')
    expect(ctx.posted()[0].catalogueVariantId).toBe('v1')
    expect(ctx.posted()[0].matchMethod).toBe('catalogue_browse')
  })

  it('KAN-975 — the title says the model once when the variant name starts with it', async () => {
    const user = userEvent.setup()
    const browsed = { ...VARIANT, variantName: 'Golf GTI' }
    install([
      {
        method: 'GET',
        match: /\/catalogue\/variants$/,
        handler: () => ({ items: [browsed], nextCursor: null, total: 1, totalIsEstimate: false, browseAvailable: true, state: 'ok' }),
      },
    ])
    renderWithProviders(<Host onCommitted={vi.fn()} />)
    await openOverlay(user)
    const overlayEl = screen.getByRole('dialog')
    await user.click(await within(overlayEl).findByRole('textbox', { name: i18n.t('catalogueBrowse.drilldown.brand') }))
    await user.click(await within(overlayEl).findByRole('option', { name: 'Volkswagen' }))
    await user.click(await within(overlayEl).findByText('Golf GTI'))

    expect(await screen.findByRole('heading', { name: 'Volkswagen Golf GTI' })).toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: 'Volkswagen Golf Golf GTI' })).not.toBeInTheDocument()
  })

  it('KAN-917 — the title names brand, model and variant; the production month reads MM.JJJJ and is sent as YYYYMM', async () => {
    const user = userEvent.setup()
    const browsed = { ...VARIANT, variantName: 'GTI', spec: { ...VARIANT.spec, productionFrom: 202604 } }
    const ctx = install([
      {
        method: 'GET',
        match: /\/catalogue\/variants$/,
        handler: () => ({ items: [browsed], nextCursor: null, total: 1, totalIsEstimate: false, browseAvailable: true, state: 'ok' }),
      },
    ])
    renderWithProviders(<Host onCommitted={vi.fn()} />)
    await openOverlay(user)
    const overlayEl = screen.getByRole('dialog')
    await user.click(await within(overlayEl).findByRole('textbox', { name: i18n.t('catalogueBrowse.drilldown.brand') }))
    await user.click(await within(overlayEl).findByRole('option', { name: 'Volkswagen' }))
    await user.click(await within(overlayEl).findByText('GTI'))

    expect(await screen.findByRole('heading', { name: 'Volkswagen Golf GTI' })).toBeInTheDocument()
    const month = screen.getByRole('textbox', { name: i18n.t('catalogueBrowse.columns.productionFrom') })
    expect(month).toHaveValue('04.2026')

    await user.clear(month)
    await user.type(month, '202605')
    await user.tab()
    expect(await screen.findByText(i18n.t('configurator.spec.yearMonthInvalid'))).toBeInTheDocument()
    expect(month).toHaveValue('04.2026') // never kept on screen: back to what a save sends

    await user.clear(month)
    await user.type(month, '05.2026')
    await user.tab()
    expect(screen.queryByText(i18n.t('configurator.spec.yearMonthInvalid'))).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: i18n.t('configurator.saveNew') }))
    await waitFor(() => expect(ctx.posted().length).toBe(1))
    expect((ctx.posted()[0].spec as Record<string, unknown>).productionFrom).toBe(202605)
  })

  it('KAN-43 (C-E) — picking a catalogue colour and typing a wheels description both reach the save body', async () => {
    const user = userEvent.setup()
    // KAN-211: the paint type is the advisor's pick from the `colour_type` list.
    const ctx = install([
      {
        method: 'GET',
        match: /\/reference-data\/colour_type$/,
        handler: () => ({
          items: [
            { id: 'ct-1', listCode: 'colour_type', valueCode: 'metallic', labelDe: 'Metallic', labelFr: 'Métallisé', labelIt: 'Metallizzato', labelEn: 'Metallic', sortOrder: 0, active: true, version: 1 },
          ],
          nextCursor: null,
        }),
      },
    ])
    renderWithProviders(<Host onCommitted={vi.fn()} />)
    await openOverlay(user)

    const overlayEl = screen.getByRole('dialog')
    await pickGolfGti(user, overlayEl)
    await screen.findByText(i18n.t('configurator.spec.groups.powertrain'))

    await user.click(screen.getByText(i18n.t('configurator.sections.colour')))
    const pickers = await screen.findAllByLabelText(i18n.t('configurator.colour.pickFromCatalogue'))
    await user.click(pickers[0])
    await user.click(await screen.findByRole('option', { name: 'Rosso competizione' }))
    await user.type(screen.getByLabelText(i18n.t('configurator.wheels.description')), '19" Turini')
    await user.click(screen.getByTestId('exteriorColourType-select'))
    await user.click(await screen.findByRole('option', { name: 'Metallic' }))

    // The catalogue's own tyre dimension is shown as reference material.
    expect(screen.getByTestId('tyre-spec-table')).toBeInTheDocument()
    expect(screen.getByText('nur mit Leichtmetallfelgen')).toBeInTheDocument()

    await user.click(screen.getByText(i18n.t('configurator.sections.images')))
    expect(await screen.findByTestId('images-tab')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: i18n.t('configurator.saveNew') }))

    await waitFor(() => expect(ctx.posted().length).toBe(1))
    const body = ctx.posted()[0]
    expect(body.exteriorColour).toBe('Rosso competizione')
    expect(body.exteriorColourSurcharge).toBe('1100.00')
    expect(body.wheels).toBe('19" Turini')
    expect(body.exteriorColourType).toBe('metallic') // KAN-211
    expect(body.interiorColourType).toBeNull()
  })

  it('KAN-43 (C-E) — selecting a catalogue option carries it into a separate options save', async () => {
    const user = userEvent.setup()
    const ctx = install()
    renderWithProviders(<Host onCommitted={vi.fn()} />)
    await openOverlay(user)

    const overlayEl = screen.getByRole('dialog')
    await pickGolfGti(user, overlayEl)
    await screen.findByText(i18n.t('configurator.spec.groups.powertrain'))

    await user.click(screen.getByText(i18n.t('configurator.sections.options')))
    const optionRow = await screen.findByText('Navigation Pro')
    await user.click(within(optionRow.closest('[data-testid^="option-row-"]') as HTMLElement).getByRole('checkbox'))

    await user.click(screen.getByRole('button', { name: i18n.t('configurator.saveNew') }))

    await waitFor(() => expect(ctx.postedOptions().length).toBe(1))
    const body = ctx.postedOptions()[0] as { options: Record<string, unknown>[] }
    expect(body.options).toHaveLength(1)
    expect(body.options[0]).toMatchObject({
      variantOptionId: 'opt-1',
      optionCode: 'NAV',
      description: 'Navigation Pro',
      price: '1800.00',
      selected: true,
    })
  })

  it('KAN-43 (C-E) — a failed options-save after a successful main save does not desync the version (no 409-loop)', async () => {
    const user = userEvent.setup()
    let optionsAttempts = 0
    const ctx = install([
      {
        method: 'PATCH',
        match: /\/configurations\/cfg-1\/options$/,
        handler: () => {
          optionsAttempts += 1
          if (optionsAttempts === 1) return status(500, { error: { code: 'internal', message: 'boom' } })
          return {
            id: 'cfg-1', tenantId: 't1', source: 'provider', mode: 'build', catalogueMatchStatus: 'matched',
            matchMethod: 'catalogue_browse', catalogueVariantId: 'v1', catalogueVariantLabel: null,
            vehicleId: null, vehicleLabel: null, vin: null, stammnummer: null, typeApprovalNumber: null,
            firstRegistrationDate: null, licencePlate: null, mileageKm: null, brandDisplayName: 'Volkswagen',
            modelGroupName: 'Golf', variantName: 'Golf GTI', vehicleKind: null, fuelType: null, bodyStyle: null,
            drivetrain: null, transmission: null, exteriorColour: null, interiorColour: null,
            exteriorColourSurcharge: null, interiorColourSurcharge: null, wheels: null, wheelsSurcharge: null,
            spec: {}, overriddenFields: [], options: [], notes: null, version: 3,
            createdAt: '2026-01-01T00:00:00Z', updatedAt: '2026-01-01T00:00:00Z',
          }
        },
      },
    ])
    renderWithProviders(<Host onCommitted={vi.fn()} />)
    await openOverlay(user)

    const overlayEl = screen.getByRole('dialog')
    await pickGolfGti(user, overlayEl)
    await screen.findByText(i18n.t('configurator.spec.groups.powertrain'))

    // First save: nothing selected yet — establishes cfg-1 at version 1,
    // no options call made at all.
    await user.click(screen.getByRole('button', { name: i18n.t('configurator.saveNew') }))
    await waitFor(() => expect(ctx.posted().length).toBe(1))

    await user.click(screen.getByText(i18n.t('configurator.sections.options')))
    const optionRow = await screen.findByText('Navigation Pro')
    await user.click(within(optionRow.closest('[data-testid^="option-row-"]') as HTMLElement).getByRole('checkbox'))

    // Second save: the main PATCH succeeds (server bumps to version 2),
    // then the options PATCH fails (simulated) — a distinct error shows.
    await user.click(screen.getByRole('button', { name: i18n.t('configurator.save') }))
    await screen.findByText(i18n.t('configurator.saveOptionsError'))
    await waitFor(() => expect(ctx.posted().length).toBe(2))

    // Third save (retry): if `currentVersion` was correctly advanced to 2
    // after the second save's successful main PATCH, this one sends
    // If-Match: 2 — the exact version the server (this fake's own
    // `version` counter) is actually holding. A stale If-Match: 1 here is
    // the 409-loop symptom the fix prevents.
    await user.click(screen.getByRole('button', { name: i18n.t('configurator.save') }))
    await waitFor(() => expect(ctx.posted().length).toBe(3))
    const mainPatchCalls = ctx.backend.callsTo(/\/configurations\/cfg-1$/, 'PATCH')
    expect(mainPatchCalls[mainPatchCalls.length - 1].headers.get('If-Match')).toBe('2')
    await waitFor(() => expect(optionsAttempts).toBe(2))
  })

  it('KAN-43 (C-E) — a save after the catalogue specification failed to load never sends an authoritative empty options list', async () => {
    const user = userEvent.setup()
    const ctx = install([
      { method: 'GET', match: /\/catalogue\/variants\/v1\/specification$/, handler: () => status(500) },
    ])
    renderWithProviders(<Host onCommitted={vi.fn()} />)
    await openOverlay(user)

    const overlayEl = screen.getByRole('dialog')
    await pickGolfGti(user, overlayEl)
    await screen.findByText(i18n.t('configurator.spec.groups.powertrain'))

    await user.click(screen.getByText(i18n.t('configurator.sections.options')))
    await screen.findByTestId('options-load-error')

    // First save: no options were ever selectable (the fetch failed), so
    // nothing is sent — correct, matches "nothing to say yet".
    await user.click(screen.getByRole('button', { name: i18n.t('configurator.saveNew') }))
    await waitFor(() => expect(ctx.posted().length).toBe(1))
    expect(ctx.postedOptions().length).toBe(0)

    // Second save, spec still never loaded: must still not send anything —
    // sending `{ options: [] }` here would tell the server this
    // configuration has zero options at all, including zero included
    // equipment, purely because the fetch never resolved.
    await user.click(screen.getByRole('button', { name: i18n.t('configurator.save') }))
    await waitFor(() => expect(ctx.posted().length).toBe(2))
    expect(ctx.postedOptions().length).toBe(0)
  })

  it('KAN-43 (C-E) — unchecking then rechecking a selected option preserves an edited equipment-feature list', async () => {
    const user = userEvent.setup()
    const ctx = install([
      {
        method: 'GET',
        match: /\/reference-data\/equipment_feature$/,
        handler: () => ({
          items: [
            { valueCode: 'navigation', labelDe: 'Navigation', labelFr: 'Navigation', labelIt: 'Navigazione', labelEn: 'Navigation', active: true },
            { valueCode: 'air_conditioning', labelDe: 'Klimaanlage', labelFr: 'Climatisation', labelIt: 'Climatizzatore', labelEn: 'Air conditioning', active: true },
            // Retired: still labels a stored code, never offered (KAN-239).
            { valueCode: 'cassette', labelDe: 'Kassettendeck', labelFr: 'Lecteur cassette', labelIt: 'Mangianastri', labelEn: 'Cassette deck', active: false },
          ],
          nextCursor: null,
        }),
      },
    ])
    renderWithProviders(<Host onCommitted={vi.fn()} />)
    await openOverlay(user)

    const overlayEl = screen.getByRole('dialog')
    await pickGolfGti(user, overlayEl)
    await screen.findByText(i18n.t('configurator.spec.groups.powertrain'))

    await user.click(screen.getByText(i18n.t('configurator.sections.options')))
    const optionRow = (await screen.findByText('Navigation Pro')).closest('[data-testid^="option-row-"]') as HTMLElement

    // Check it, then add an equipment feature the catalogue didn't list.
    await user.click(within(optionRow).getByRole('checkbox'))
    const picker = within(optionRow).getByPlaceholderText(i18n.t('configurator.options.addFeature'))
    await user.click(picker)
    const klima = await screen.findByRole('option', { name: 'Klimaanlage' })
    expect(screen.queryByRole('option', { name: 'Kassettendeck' })).not.toBeInTheDocument()
    await user.click(klima)
    expect(within(optionRow).getByText('Klimaanlage')).toBeInTheDocument()

    // Uncheck, then recheck — the correction must survive.
    await user.click(within(optionRow).getByRole('checkbox'))
    await user.click(within(optionRow).getByRole('checkbox'))
    expect(within(optionRow).getByText('Klimaanlage')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: i18n.t('configurator.saveNew') }))
    await waitFor(() => expect(ctx.postedOptions().length).toBe(1))
    const body = ctx.postedOptions()[0] as { options: { equipmentFeatures: string[] }[] }
    expect(body.options[0].equipmentFeatures).toEqual(expect.arrayContaining(['air_conditioning']))
  })

  it('KAN-239 — an equipment-feature list that failed to load marks the option\'s feature codes, never shows them as labels', async () => {
    const user = userEvent.setup()
    install([
      { method: 'GET', match: /\/reference-data\/equipment_feature$/, handler: () => ({ __status: 500, body: {} }) },
      {
        method: 'GET',
        match: /\/catalogue\/variants\/v1\/specification$/,
        handler: () => ({
          hasCatalogueMatch: true, hasProviderConnection: true, packagesAvailable: true, imagesAvailable: false, details: detailsPresent,
          dealerCanUploadImages: false, options: [{ ...CATALOGUE_OPTION, equipmentFeatures: ['navigation'] }],
          colours: [], tyreSpecs: [], images: [], optionRelations: [],
        }),
      },
    ])
    renderWithProviders(<Host onCommitted={vi.fn()} />)
    await openOverlay(user)

    await pickGolfGti(user, screen.getByRole('dialog'))
    await screen.findByText(i18n.t('configurator.spec.groups.powertrain'))
    await user.click(screen.getByText(i18n.t('configurator.sections.options')))
    const optionRow = (await screen.findByText('Navigation Pro')).closest('[data-testid^="option-row-"]') as HTMLElement
    await user.click(within(optionRow).getByRole('checkbox'))

    expect(await within(optionRow).findByText('⚠ navigation')).toBeInTheDocument()
  })

  it('KAN-43 (C-E) — a manual configuration shows no catalogue options, and never posts an options save', async () => {
    const user = userEvent.setup()
    const ctx = install()
    renderWithProviders(<Host onCommitted={vi.fn()} />)
    await openOverlay(user)

    await user.click(screen.getByRole('button', { name: i18n.t('configurator.find.manual') }))
    await screen.findByText(i18n.t('configurator.spec.groups.powertrain'))

    await user.click(screen.getByText(i18n.t('configurator.sections.options')))
    expect(screen.getByTestId('options-no-catalogue-variant')).toBeInTheDocument()

    await user.click(screen.getByText(i18n.t('configurator.sections.specification')))
    await pickCodedFields()
    await user.click(screen.getByRole('button', { name: i18n.t('configurator.saveNew') }))
    await waitFor(() => expect(ctx.posted().length).toBe(1))
    expect(ctx.postedOptions().length).toBe(0)
  })
})

describe('ConfiguratorOverlay — one Idempotency-Key per first save (KAN-266)', () => {
  // The first POST /configurations fails; every later one succeeds.
  function installFailingFirstCreate() {
    let attempts = 0
    const ctx = install([
      {
        method: 'POST',
        match: /\/configurations$/,
        handler: (req) => {
          attempts += 1
          if (attempts === 1) return status(503, { error: { code: 'unavailable', message: 'Try again.', details: null } })
          const b = req.body as Record<string, unknown>
          return status(201, {
            id: 'cfg-1', tenantId: 't1', source: b.source, mode: b.mode, catalogueMatchStatus: 'matched',
            matchMethod: b.matchMethod, catalogueVariantId: b.catalogueVariantId ?? null, catalogueVariantLabel: null,
            vehicleId: null, vehicleLabel: null, vin: null, stammnummer: null, typeApprovalNumber: null,
            firstRegistrationDate: null, licencePlate: null, mileageKm: null, brandDisplayName: 'Volkswagen',
            modelGroupName: 'Golf', variantName: 'Golf GTI', vehicleKind: null, fuelType: null, bodyStyle: null,
            drivetrain: null, transmission: null, exteriorColour: null, interiorColour: null,
            exteriorColourSurcharge: null, interiorColourSurcharge: null, wheels: b.wheels ?? null, wheelsSurcharge: null,
            spec: {}, overriddenFields: [], options: [], notes: null, version: 1,
            createdAt: '2026-01-01T00:00:00Z', updatedAt: '2026-01-01T00:00:00Z',
          })
        },
      },
    ])
    const keys = () => ctx.backend.callsTo(/\/configurations$/, 'POST').map((call) => call.headers.get('Idempotency-Key'))
    return { keys }
  }

  async function pickVariant(user: ReturnType<typeof userEvent.setup>) {
    await openOverlay(user)
    await pickGolfGti(user, screen.getByRole('dialog'))
    await screen.findByText(i18n.t('configurator.spec.groups.powertrain'))
  }

  it('a first save retried after a failure carries the same key, so the server replays instead of creating twice', async () => {
    const user = userEvent.setup()
    const { keys } = installFailingFirstCreate()
    const onCommitted = vi.fn()
    renderWithProviders(<Host onCommitted={onCommitted} />)
    await pickVariant(user)

    await user.click(screen.getByRole('button', { name: i18n.t('configurator.saveNew') }))
    await waitFor(() => expect(keys()).toHaveLength(1))
    await user.click(screen.getByRole('button', { name: i18n.t('configurator.saveNew') }))
    await waitFor(() => expect(onCommitted).toHaveBeenCalled())

    expect(keys()).toHaveLength(2)
    expect(keys()[0]).toBeTruthy()
    expect(keys()[1]).toBe(keys()[0])
  })

  it('a draft changed after a failed first save is another request and gets a new key', async () => {
    const user = userEvent.setup()
    const { keys } = installFailingFirstCreate()
    renderWithProviders(<Host onCommitted={vi.fn()} />)
    await pickVariant(user)

    await user.click(screen.getByRole('button', { name: i18n.t('configurator.saveNew') }))
    await waitFor(() => expect(keys()).toHaveLength(1))
    await user.click(screen.getByText(i18n.t('configurator.sections.colour')))
    await user.type(screen.getByLabelText(i18n.t('configurator.wheels.description')), '19" Turini')
    await user.click(screen.getByRole('button', { name: i18n.t('configurator.saveNew') }))
    await waitFor(() => expect(keys()).toHaveLength(2))

    expect(keys()[0]).toBeTruthy()
    expect(keys()[1]).toBeTruthy()
    expect(keys()[1]).not.toBe(keys()[0])
  })
})

// KAN-351 — a VIN the API
// refuses (422 on `vin`) is said in the overlay's error, translated, never
// as the generic save error or the API's English text.
describe('ConfiguratorOverlay — a refused VIN is said in the user language (KAN-351)', () => {
  it('a 422 on vin shows the translated VIN rule', async () => {
    await i18n.changeLanguage('fr')
    try {
      const user = userEvent.setup()
      install([
        {
          method: 'POST',
          match: /\/configurations$/,
          handler: () =>
            status(422, {
              error: {
                code: 'unprocessable_entity',
                message: 'Request validation failed.',
                details: { errors: [{ loc: ['body', 'vin'], msg: 'Value error, invalid VIN', type: 'value_error' }] },
              },
            }),
        },
      ])
      renderWithProviders(<Host onCommitted={vi.fn()} />)
      await openOverlay(user)
      await pickGolfGti(user, screen.getByRole('dialog'))
      await screen.findByText(i18n.t('configurator.spec.groups.powertrain'))

      await user.click(screen.getByRole('button', { name: i18n.t('configurator.saveNew') }))

      expect(await screen.findByText(i18n.t('common.invalidVin'))).toBeInTheDocument()
      expect(screen.queryByText(i18n.t('configurator.saveError'))).toBeNull()
      expect(screen.queryByText('Request validation failed.')).toBeNull()
    } finally {
      await i18n.changeLanguage('de')
    }
  })
})

// KAN-1368 — a Stammnummer that is not nine digits (KAN-1313: 422 on `stammnummer`) names the field
// and the form it wants, in the user's language, never the general save error. The words are
// written out, never read back through i18n.t().
describe('ConfiguratorOverlay — a refused Stammnummer names its form (KAN-1368)', () => {
  it.each([
    ['de', 'Stammnummer: Geben Sie die neun Ziffern ein, mit oder ohne Punkte, z. B. 123.456.789.'],
    ['fr', 'Numéro souche : saisissez les neuf chiffres, avec ou sans points, p. ex. 123.456.789.'],
  ] as const)('a 422 on stammnummer says the field sentence (%s)', async (language, words) => {
    await i18n.changeLanguage(language)
    try {
      const user = userEvent.setup()
      install([
        {
          method: 'POST',
          match: /\/configurations$/,
          handler: () =>
            status(422, {
              error: {
                code: 'unprocessable_entity',
                message: 'Request validation failed.',
                details: { errors: [{ loc: ['body', 'stammnummer'], msg: 'Value error, nine digits', type: 'value_error' }] },
              },
            }),
        },
      ])
      renderWithProviders(<Host onCommitted={vi.fn()} />)
      await openOverlay(user)
      await pickGolfGti(user, screen.getByRole('dialog'))
      await screen.findByText(i18n.t('configurator.spec.groups.powertrain'))

      await user.click(screen.getByRole('button', { name: i18n.t('configurator.saveNew') }))

      expect(await screen.findByText(words)).toBeInTheDocument()
      expect(screen.queryByText(i18n.t('configurator.saveError'))).toBeNull()
      expect(screen.queryByText('Request validation failed.')).toBeNull()
    } finally {
      await i18n.changeLanguage('de')
    }
  })
})
