// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest'
import { useLocation } from 'react-router-dom'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend, status, type FakeRoute } from '../../../test/fakeBackend'
import { CODED_REFERENCE_ROUTES, configurationRead, pickCodedFields } from '../../vehicle/test/configuratorFixtures'
import { toSwissLocale } from '../../../i18n'
import type { StockItemRead } from '../../../api/types'
import { DetailsTab } from './stock-detail/DetailsTab'
import { StockListPage } from '../pages/StockListPage'

// C-F (KAN-10, FR-C-13) — the Stock host. "Add to pipeline" opens the
// configurator as an overlay with BOTH modes (build for a factory order,
// record for a car being bought in), and the stock item it creates carries
// the configuration, which its detail renders through the one summary card.
//
// KAN-1263 (Anto, 22./23.12.2026): the configurator's save is «Weiter» here — it
// saves the configuration and leads to the take-in's second step, «Angaben fürs
// Lager»; the car is created by that step's «Ins Lager aufnehmen», never before.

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

const CATALOGUE: FakeRoute[] = [
  { method: 'GET', match: /\/catalogue\/model-groups$/, handler: () => ({ items: [] }) },
  { method: 'GET', match: /\/catalogue\/facets$/, handler: () => ({ browseAvailable: true, coded: {}, numeric: {} }) },
  {
    method: 'GET',
    match: /\/catalogue\/variants$/,
    handler: () => ({ items: [], nextCursor: null, total: 0, totalIsEstimate: false, browseAvailable: true }),
  },
  ...CODED_REFERENCE_ROUTES,
  { method: 'GET', match: /\/reference-data\//, handler: () => ({ items: [], nextCursor: null }) },
  { method: 'GET', match: /^\/inventory\/stock-items$/, handler: () => ({ items: [], nextCursor: null, total: 0, totalIsEstimate: false }) },
  { method: 'GET', match: /^\/dealerships\/[^/]+\/locations$/, handler: () => ({ items: [] }) },
]

const next = () => i18n.t('stockIntake.next')
const takeIn = () => i18n.t('stockIntake.takeIn')

// KAN-463: an empty list offers the header's «Fahrzeug aufnehmen» again in
// its empty state; the tests open the header's (the first).
function LocationProbe() {
  return <div data-testid="path">{useLocation().pathname}</div>
}

describe('Stock list — add to pipeline (FR-C-13)', () => {
  it('offers both modes and creates a pipeline item carrying the configuration', async () => {
    const user = userEvent.setup()
    const created: Record<string, unknown>[] = []
    installFakeBackend([
      {
        method: 'POST',
        match: /^\/configurations$/,
        handler: (req) => ({
          __status: 201,
          body: configurationRead({
            id: 'cfg-r', mode: (req.body as { mode: 'build' | 'record' }).mode, source: 'manual', catalogueVariantId: null,
            brandDisplayName: 'Subaru', modelGroupName: 'Justy', variantName: 'G3X', mileageKm: 148000,
          }),
        }),
      },
      {
        method: 'POST',
        match: /^\/inventory\/stock-items$/,
        handler: (req) => {
          created.push(req.body as Record<string, unknown>)
          return { __status: 201, body: { id: 'si-9', stockNumber: 'S-00099' } }
        },
      },
      ...CATALOGUE,
    ])
    renderWithProviders(
      <>
        <LocationProbe />
        <StockListPage />
      </>,
      { route: '/stock' },
    )

    // A half-typed search on the list underneath must survive the overlay.
    const search = await screen.findByPlaceholderText(i18n.t('stockList.searchPlaceholder'))
    await user.type(search, 'Justy')
    await user.click(screen.getAllByRole('button', { name: i18n.t('stockList.newStockItem') })[0])
    const overlay = await screen.findByRole('dialog')
    expect(screen.getByPlaceholderText(i18n.t('stockList.searchPlaceholder'))).toHaveValue('Justy')
    expect(screen.getByTestId('path')).toHaveTextContent('/stock')
    const kinds = within(overlay).getByRole('group', { name: i18n.t('stockIntake.kind.label') })
    expect(within(kinds).getByRole('button', { name: i18n.t('stockIntake.kind.new') })).toHaveAttribute('aria-pressed', 'true')
    expect(within(kinds).getByRole('button', { name: i18n.t('stockIntake.kind.used') })).toHaveAttribute('aria-pressed', 'false')

    await user.click(within(kinds).getByRole('button', { name: i18n.t('stockIntake.kind.used') }))
    await user.click(within(overlay).getByRole('button', { name: i18n.t('configurator.find.manual') }))
    await pickCodedFields()
    await user.click(await within(overlay).findByRole('button', { name: next() }))

    // The configuration is saved; the car is not in stock before the second step's act.
    expect(await within(overlay).findByRole('heading', { name: i18n.t('stockIntake.facts.title') })).toBeInTheDocument()
    expect(created).toHaveLength(0)
    await user.click(within(overlay).getByRole('button', { name: takeIn() }))

    await waitFor(() => expect(created).toHaveLength(1))
    expect(created[0]).toMatchObject({ condition: 'used', configurationId: 'cfg-r', odometerKm: 148000 })
    // KAN-556 (ADR-117 (2)): the server names the car by its configuration.
    expect(created[0]).not.toHaveProperty('vehicleLabel')
    await waitFor(() => expect(screen.getByTestId('path')).toHaveTextContent('/stock/si-9'))
  })

  it('keeps the overlay open with the reason when the pipeline item cannot be created', async () => {
    const user = userEvent.setup()
    installFakeBackend([
      {
        method: 'POST',
        match: /^\/configurations$/,
        handler: () => ({ __status: 201, body: configurationRead({ source: 'manual', catalogueVariantId: null }) }),
      },
      { method: 'POST', match: /^\/inventory\/stock-items$/, handler: () => status(500, { error: { code: 'x', message: 'x' } }) },
      ...CATALOGUE,
    ])
    renderWithProviders(<StockListPage />, { route: '/stock' })

    await user.click((await screen.findAllByRole('button', { name: i18n.t('stockList.newStockItem') }))[0])
    const overlay = await screen.findByRole('dialog')
    await user.click(within(overlay).getByRole('button', { name: i18n.t('configurator.find.manual') }))
    await pickCodedFields()
    await user.click(await within(overlay).findByRole('button', { name: next() }))
    await user.click(await within(overlay).findByRole('button', { name: takeIn() }))

    // The take-in's own words: the flow never says «Pipeline» (Anto, 23.12.2026, answer 14).
    expect(await within(overlay).findByText('Das Fahrzeug konnte nicht ins Lager aufgenommen werden.')).toBeInTheDocument()
    expect(within(overlay).getByRole('heading', { name: i18n.t('stockIntake.facts.title') })).toBeInTheDocument()
  })

  it('Back after a saved configuration starts a new one: the next save is a POST, never a PATCH of the first (KAN-261)', async () => {
    // The configuration is saved and the take-in is at its second step.
    // «Zurück» → Back → another car → «Weiter» must create a second
    // configuration; PATCHing the first with the other car's draft would
    // leave one configuration describing two cars (FR-C-11).
    const user = userEvent.setup()
    let created = 0
    const backend = installFakeBackend([
      {
        method: 'POST',
        match: /^\/configurations$/,
        handler: () => {
          created += 1
          return { __status: 201, body: configurationRead({ id: `cfg-${created}`, source: 'manual', catalogueVariantId: null }) }
        },
      },
      { method: 'PATCH', match: /^\/configurations\/[^/]+$/, handler: () => configurationRead({ id: 'cfg-1' }) },
      { method: 'PATCH', match: /^\/configurations\/[^/]+\/options$/, handler: () => configurationRead({ id: 'cfg-1' }) },
      ...CATALOGUE,
    ])
    renderWithProviders(<StockListPage />, { route: '/stock' })

    await user.click((await screen.findAllByRole('button', { name: i18n.t('stockList.newStockItem') }))[0])
    const overlay = await screen.findByRole('dialog')
    await user.click(within(overlay).getByRole('button', { name: i18n.t('configurator.find.manual') }))
    await pickCodedFields()
    await user.click(await within(overlay).findByRole('button', { name: next() }))
    await user.click(await within(overlay).findByRole('button', { name: i18n.t('stockIntake.back') }))

    await user.click(await within(overlay).findByRole('button', { name: i18n.t('configurator.configure.back') }))
    await user.click(await within(overlay).findByRole('button', { name: i18n.t('configurator.find.manual') }))
    await pickCodedFields()
    await user.click(await within(overlay).findByRole('button', { name: next() }))

    await waitFor(() => expect(backend.callsTo(/^\/configurations$/, 'POST')).toHaveLength(2))
    expect(backend.callsTo(/^\/configurations\/cfg-1$/, 'PATCH')).toHaveLength(0)
    const [first, second] = backend.callsTo(/^\/configurations$/, 'POST').map((call) => call.headers.get('Idempotency-Key'))
    expect(second).not.toBe(first)
  })

  it('Back is not offered while the first save is in flight, so its result cannot be PATCHed by the next car (KAN-261)', async () => {
    const user = userEvent.setup()
    let release: () => void = () => {}
    const backend = installFakeBackend([
      {
        method: 'POST',
        match: /^\/configurations$/,
        handler: () =>
          new Promise((resolve) => {
            release = () => resolve({ __status: 201, body: configurationRead({ id: 'cfg-1', source: 'manual', catalogueVariantId: null }) })
          }),
      },
      ...CATALOGUE,
    ])
    renderWithProviders(<StockListPage />, { route: '/stock' })

    await user.click((await screen.findAllByRole('button', { name: i18n.t('stockList.newStockItem') }))[0])
    const overlay = await screen.findByRole('dialog')
    await user.click(within(overlay).getByRole('button', { name: i18n.t('configurator.find.manual') }))
    await pickCodedFields()
    await user.click(await within(overlay).findByRole('button', { name: next() }))

    await waitFor(() => expect(backend.callsTo(/^\/configurations$/, 'POST')).toHaveLength(1))
    expect(within(overlay).getByRole('button', { name: i18n.t('configurator.configure.back') })).toBeDisabled()
    release()
    // Saved: the second step; back in the configurator, Back is offered again.
    await user.click(await within(overlay).findByRole('button', { name: i18n.t('stockIntake.back') }))
    expect(await within(overlay).findByRole('button', { name: i18n.t('configurator.configure.back') })).toBeEnabled()
  })

  it('Back forgets the VIN typed for the first car: the next configuration does not carry it (KAN-261)', async () => {
    const user = userEvent.setup()
    const backend = installFakeBackend([
      {
        method: 'POST',
        match: /^\/configurations$/,
        handler: () => ({ __status: 201, body: configurationRead({ id: 'cfg-1', source: 'manual', catalogueVariantId: null }) }),
      },
      { method: 'GET', match: /\/vehicle-identification/, handler: () => ({ matches: [], notes: [] }) },
      ...CATALOGUE,
    ])
    renderWithProviders(<StockListPage />, { route: '/stock' })

    await user.click((await screen.findAllByRole('button', { name: i18n.t('stockList.newStockItem') }))[0])
    const overlay = await screen.findByRole('dialog')
    await user.type(within(overlay).getByRole('textbox', { name: (n) => n.startsWith(i18n.t('configurator.find.idLabel')) }), 'WVWZZZ1KZAW000001')
    await user.click(within(overlay).getByRole('button', { name: i18n.t('configurator.find.manual') }))
    await user.click(await within(overlay).findByRole('button', { name: i18n.t('configurator.configure.back') }))
    // KAN-1296: a typed VIN is an entry, so Back asks before it forgets it.
    await user.click(await screen.findByRole('button', { name: i18n.t('common.discardQuestion.discard') }))
    await user.click(await within(overlay).findByRole('button', { name: i18n.t('configurator.find.manual') }))
    await pickCodedFields()
    await user.click(await within(overlay).findByRole('button', { name: next() }))

    await waitFor(() => expect(backend.callsTo(/^\/configurations$/, 'POST')).toHaveLength(1))
    const [created] = backend.callsTo(/^\/configurations$/, 'POST')
    expect((created.body as { vin: string | null }).vin).toBeNull()
  })

  it('a pipeline item retried after a failure carries the same Idempotency-Key (KAN-266)', async () => {
    // The first create fails (had its response been lost, the server would
    // hold the item): «Ins Lager aufnehmen» again re-sends the same request under
    // the same key, so the server replays instead of adding the car twice.
    const user = userEvent.setup()
    const config = configurationRead({ source: 'manual', catalogueVariantId: null })
    let attempts = 0
    const backend = installFakeBackend([
      { method: 'POST', match: /^\/configurations$/, handler: () => ({ __status: 201, body: config }) },
      { method: 'PATCH', match: /^\/configurations\/[^/]+$/, handler: () => config },
      { method: 'PATCH', match: /^\/configurations\/[^/]+\/options$/, handler: () => config },
      {
        method: 'POST',
        match: /^\/inventory\/stock-items$/,
        handler: () => {
          attempts += 1
          if (attempts === 1) return status(503, { error: { code: 'unavailable', message: 'Try again.', details: null } })
          return { __status: 201, body: { id: 'si-9' } }
        },
      },
      ...CATALOGUE,
    ])
    renderWithProviders(
      <>
        <StockListPage />
        <LocationProbe />
      </>,
      { route: '/stock' },
    )

    await user.click((await screen.findAllByRole('button', { name: i18n.t('stockList.newStockItem') }))[0])
    const overlay = await screen.findByRole('dialog')
    await user.click(within(overlay).getByRole('button', { name: i18n.t('configurator.find.manual') }))
    await pickCodedFields()
    await user.click(await within(overlay).findByRole('button', { name: next() }))
    await user.click(await within(overlay).findByRole('button', { name: takeIn() }))
    expect(await within(overlay).findByText(i18n.t('stockList.addToPipelineError'))).toBeInTheDocument()
    await user.click(within(overlay).getByRole('button', { name: takeIn() }))
    await waitFor(() => expect(screen.getByTestId('path')).toHaveTextContent('/stock/si-9'))

    const keys = backend.callsTo(/^\/inventory\/stock-items$/, 'POST').map((call) => call.headers.get('Idempotency-Key'))
    expect(keys).toHaveLength(2)
    expect(keys[0]).toBeTruthy()
    expect(keys[1]).toBe(keys[0])
  })
})

describe('Stock list — add to pipeline, one key per opening (KAN-266)', () => {
  it('the same pipeline item sent after closing and reopening the configurator gets a new key', async () => {
    // Without the renew on opening, the key of a failed create would follow
    // the button to the next opening and replay whatever it was bound to.
    const user = userEvent.setup()
    const config = configurationRead({ source: 'manual', catalogueVariantId: null })
    let attempts = 0
    const backend = installFakeBackend([
      { method: 'POST', match: /^\/configurations$/, handler: () => ({ __status: 201, body: config }) },
      {
        method: 'POST',
        match: /^\/inventory\/stock-items$/,
        handler: () => {
          attempts += 1
          if (attempts === 1) return status(503, { error: { code: 'unavailable', message: 'Try again.', details: null } })
          return { __status: 201, body: { id: 'si-9' } }
        },
      },
      ...CATALOGUE,
    ])
    renderWithProviders(
      <>
        <StockListPage />
        <LocationProbe />
      </>,
      { route: '/stock' },
    )
    const addThroughANewConfiguration = async () => {
      await user.click((await screen.findAllByRole('button', { name: i18n.t('stockList.newStockItem') }))[0])
      const overlay = await screen.findByRole('dialog')
      await user.click(within(overlay).getByRole('button', { name: i18n.t('configurator.find.manual') }))
      await pickCodedFields()
      await user.click(await within(overlay).findByRole('button', { name: next() }))
      await user.click(await within(overlay).findByRole('button', { name: takeIn() }))
      return overlay
    }

    const overlay = await addThroughANewConfiguration()
    expect(await within(overlay).findByText(i18n.t('stockList.addToPipelineError'))).toBeInTheDocument()
    // The car is in no stock yet: leaving the second step asks first (ADR-401).
    await user.keyboard('{Escape}')
    await user.click(await screen.findByRole('button', { name: i18n.t('common.discardQuestion.discard') }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    await addThroughANewConfiguration()
    await waitFor(() => expect(screen.getByTestId('path')).toHaveTextContent('/stock/si-9'))

    const keys = backend.callsTo(/^\/inventory\/stock-items$/, 'POST').map((call) => call.headers.get('Idempotency-Key'))
    expect(keys).toHaveLength(2)
    expect(backend.callsTo(/^\/inventory\/stock-items$/, 'POST')[1].body).toEqual(
      backend.callsTo(/^\/inventory\/stock-items$/, 'POST')[0].body,
    )
    expect(keys[1]).toBeTruthy()
    expect(keys[1]).not.toBe(keys[0])
  })
})

describe('Stock detail — a pipeline item shows its configuration', () => {
  it('renders the shared summary card for the configuration the item points at', async () => {
    installFakeBackend([{ method: 'GET', match: /^\/configurations\/cfg-r$/, handler: () => configurationRead({ id: 'cfg-r' }) }])
    const item = {
      id: 'si-9', stockNumber: 'S-00099', vehicleLabel: 'Subaru Justy G3X', vehicleId: null, vin: null,
      listPrice: null, effectivePrice: null, firstRegistrationDate: null, odometerKm: null, isInvoiceable: false,
      purchaseDate: null, purchasePrice: null, supplierContactId: null, supplierLabel: null, notionalInputTaxAmount: null,
      notionalInputTaxApplicable: null, configurationId: 'cfg-r', configurationLabel: 'Subaru Justy G3X',
    } as unknown as StockItemRead
    renderWithProviders(
      <DetailsTab part="technical"
        item={item}
        locale={toSwissLocale('de')}
        onSaveField={vi.fn()}
        onReload={vi.fn()}
      />,
    )

    expect(await screen.findByText(i18n.t('stockDetail.configuration.title'))).toBeInTheDocument()
    expect(await screen.findByTestId('configuration-summary-card')).toBeInTheDocument()
  })
})
