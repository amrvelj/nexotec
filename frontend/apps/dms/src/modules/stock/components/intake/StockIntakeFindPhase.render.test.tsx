// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest'
import { useLocation } from 'react-router-dom'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../../i18n'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { installFakeBackend, status, type FakeRoute } from '../../../../test/fakeBackend'
import { identification } from '../../../vehicle/test/configuratorFixtures'
import { AddToPipelineButton } from '../AddToPipelineButton'

// KAN-1263 (ADR-380 (5); Anto, 22./23.12.2026) — «Fahrzeug aufnehmen» starts with a search. For an
// Occasion the one field searches our own data while the user types (the Betrieb's stock and the
// vehicle register) and asks auto-i-dat nothing; a whole VIN or Stammnummer is then looked up by
// itself, a Kontrollschild only on Enter. A car the Betrieb already holds is shown as that car,
// with the way to it, and cannot be picked.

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

const MAZDA_VIN = 'JMZDM6WE600123456'
const MAZDA = {
  id: 'veh-mazda', vehicleNumber: 'F-000101', vin: MAZDA_VIN, make: 'Mazda', model: 'CX-30', plate: 'ZH 615 230',
  stammnummer: '451287903', firstRegistrationDate: '2020-07-14',
}
const GOLF_IN_STOCK = {
  id: 'si-313', stockNumber: 'S-000313', vehicleLabel: 'VW Golf 1.5 TSI Life', createdAt: '2026-12-01T09:00:00Z',
  vin: 'WVWZZZCDZLW654321', vehicleId: 'veh-golf', leftStockAt: null,
}
const KODIAQ = { id: 'veh-kodiaq', vehicleNumber: 'F-000102', vin: 'TMBJJ7NS4M8012345', make: 'Škoda', model: 'Kodiaq', plate: null, stammnummer: null, firstRegistrationDate: null }
const KODIAQ_HELD = {
  stockItemId: 'si-296', stockNumber: 'S-000296', vehicleLabel: 'Škoda Kodiaq 2.0 TDI Style', createdAt: '2026-10-30T09:00:00Z',
  vin: null, vehicleId: 'veh-kodiaq', lifecycleStatus: 'pipeline',
}

/** A pipeline car the Betrieb holds whose VIN stands on its configuration only: no register record. */
const MAZDA_HELD = {
  stockItemId: 'si-400', stockNumber: 'S-000400', vehicleLabel: 'Mazda CX-30 2.0 e-Skyactiv G', createdAt: '2026-12-18T09:00:00Z',
  vin: MAZDA_VIN, vehicleId: null, lifecycleStatus: 'pipeline',
}

const page = (items: unknown[]) => ({ items, nextCursor: null, total: items.length, totalIsEstimate: false })

interface OwnData {
  stock?: unknown[]
  register?: unknown[]
  resolved?: unknown
  heldByVehicle?: unknown[]
  /** What `…/held?q=` answers: the same for every text, or by the text asked. */
  heldByIdentifier?: unknown[] | ((q: string) => unknown[])
  /** `…/held?q=` fails. */
  heldReadFails?: boolean
  /** The Betrieb's own plate lookups, newest first (KAN-1169). */
  plateLookups?: unknown[]
}

function install(own: OwnData = {}) {
  const routes: FakeRoute[] = [
    { method: 'GET', match: /^\/inventory\/stock-items$/, handler: () => page(own.stock ?? []) },
    {
      method: 'GET',
      match: /^\/vehicle-mdm\/search$/,
      handler: () => ({ resolved: own.resolved ?? null, pickerCandidates: [], filtered: page(own.register ?? []) }),
    },
    {
      method: 'GET',
      match: /^\/inventory\/stock-items\/held$/,
      handler: (req) => {
        if (req.params.has('vehicleId')) return { items: own.heldByVehicle ?? [] }
        if (own.heldReadFails) return status(500, { error: { code: 'internal', message: 'x', details: null } })
        const held = own.heldByIdentifier ?? []
        return { items: typeof held === 'function' ? held(req.params.get('q') ?? '') : held }
      },
    },
    { method: 'GET', match: /^\/vehicle-identification$/, handler: () => identification({ kind: 'vin', matchMethod: 'vin' }) },
    { method: 'GET', match: /^\/vehicle-identification\/plate-lookups$/, handler: () => ({ items: own.plateLookups ?? [], nextCursor: null }) },
    { method: 'GET', match: /\/catalogue\/brands$/, handler: () => ({ items: [], state: 'ok' }) },
    { method: 'GET', match: /\/catalogue\/model-groups$/, handler: () => ({ items: [], state: 'ok' }) },
    { method: 'GET', match: /\/catalogue\/facets$/, handler: () => ({ browseAvailable: true, state: 'ok', coded: {}, numeric: {} }) },
    {
      method: 'GET',
      match: /\/catalogue\/variants$/,
      handler: () => ({ items: [], nextCursor: null, total: 0, totalIsEstimate: false, browseAvailable: true, state: 'ok' }),
    },
    { method: 'GET', match: /\/reference-data\//, handler: () => ({ items: [], nextCursor: null }) },
  ]
  const backend = installFakeBackend(routes)
  return {
    backend,
    identifications: () => backend.callsTo(/^\/vehicle-identification$/, 'GET'),
  }
}

function LocationProbe() {
  return <div data-testid="path">{useLocation().pathname}</div>
}

/** Opens the take-in and chooses «Occasion»; answers the dialog and its search field. */
async function openOccasion(user: ReturnType<typeof userEvent.setup>) {
  renderWithProviders(
    <>
      <LocationProbe />
      <AddToPipelineButton />
    </>,
    { route: '/stock' },
  )
  await user.click(screen.getByRole('button', { name: i18n.t('stockList.newStockItem') }))
  const overlay = await screen.findByRole('dialog')
  await user.click(within(overlay).getByRole('button', { name: i18n.t('stockIntake.kind.used') }))
  const field = within(overlay).getByLabelText(i18n.t('stockIntake.search.label'), { exact: false })
  return { overlay, field }
}

const wait = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms))

describe('«Fahrzeug aufnehmen» — the search comes first (KAN-1263)', () => {
  it('opens on «Neuwagen» with today\'s identification field, and the pills switch to the Occasion search', async () => {
    const user = userEvent.setup()
    install()
    renderWithProviders(<AddToPipelineButton />, { route: '/stock' })
    await user.click(screen.getByRole('button', { name: i18n.t('stockList.newStockItem') }))
    const overlay = await screen.findByRole('dialog')

    expect(within(overlay).getByRole('heading', { name: 'Fahrzeug aufnehmen' })).toBeInTheDocument()
    expect(
      within(overlay).getByText('Neuwagen oder Occasion suchen, dann die Angaben ergänzen. Einkauf und Verkaufspreis kommen später, wenn es so weit ist.'),
    ).toBeInTheDocument()
    const kinds = within(overlay).getByRole('group', { name: 'Art des Fahrzeugs' })
    const neuwagen = within(kinds).getByRole('button', { name: 'Neuwagen' })
    const occasion = within(kinds).getByRole('button', { name: 'Occasion' })
    expect(neuwagen).toHaveAttribute('aria-pressed', 'true')
    expect(occasion).toHaveAttribute('aria-pressed', 'false')
    expect(within(overlay).getByLabelText(i18n.t('configurator.find.idLabel'), { exact: false })).toBeInTheDocument()

    await user.click(occasion)
    expect(occasion).toHaveAttribute('aria-pressed', 'true')
    expect(neuwagen).toHaveAttribute('aria-pressed', 'false')
    const field = within(overlay).getByLabelText('VIN, Kontrollschild oder Stammnummer', { exact: false })
    expect(field).toHaveAttribute('placeholder', 'z. B. JMZDM6WE600123456 oder ZH 615 230')
    expect(within(overlay).queryByLabelText(i18n.t('configurator.find.idLabel'), { exact: false })).not.toBeInTheDocument()
    // The phase has no act of its own: the bar carries the way out only (ADR-378).
    expect(overlay.querySelector('[data-process-bar] [data-variant="filled"]')).toBeNull()
    // Never a chain into the purchase (Anto, 10.12.2026).
    expect(within(overlay).queryByRole('button', { name: /Einkauf|publizier/i })).not.toBeInTheDocument()
    expect(within(overlay).queryByRole('tablist')).not.toBeInTheDocument()
  })

  it('shows hits from our own data while typing, and asks auto-i-dat nothing', async () => {
    const user = userEvent.setup()
    const { backend, identifications } = install({ stock: [GOLF_IN_STOCK], register: [MAZDA] })
    const { overlay, field } = await openOccasion(user)

    await user.type(field, 'g')
    await wait(450)
    expect(backend.callsTo(/^\/vehicle-mdm\/search$/)).toHaveLength(0) // one character searches nothing
    await user.type(field, 'o')

    const hits = await within(overlay).findByRole('list', { name: 'Treffer' })
    expect(within(overlay).getByText('2 Treffer')).toBeInTheDocument()
    const [stockRead] = backend.callsTo(/^\/inventory\/stock-items$/, 'GET')
    expect(stockRead.params.get('q')).toBe('go')
    expect(stockRead.params.get('limit')).toBe('5')
    const [registerRead] = backend.callsTo(/^\/vehicle-mdm\/search$/, 'GET')
    expect(registerRead.params.get('q')).toBe('go')
    expect(registerRead.params.get('limit')).toBe('5')
    await waitFor(() =>
      expect(backend.callsTo(/^\/inventory\/stock-items\/held$/, 'GET').map((call) => call.params.toString()).sort()).toEqual([
        'q=go',
        'vehicleId=veh-mazda',
      ]),
    )

    // The register's car is a hit to pick, named with what tells it apart.
    const mazda = within(hits).getByRole('button', { name: /Mazda CX-30/ })
    expect(mazda).toHaveTextContent('Erstinverkehrsetzung 14.07.2020 · VIN JMZDM6WE600123456 · ZH 615 230 · Stammnummer 451.287.903')
    // A car in stock found by name is a plain line with the way to it — no warning (the user may be
    // taking in another Golf; Anto, 23.12.2026, answer 11) — and no button to pick it.
    expect(within(hits).queryByTestId('stock-intake-held')).not.toBeInTheDocument()
    const held = within(hits).getByTestId('stock-intake-in-stock')
    expect(held).toHaveTextContent('VW Golf 1.5 TSI Life')
    expect(held).toHaveTextContent('Im Lager: S-000313')
    expect(held).not.toHaveTextContent('Ein Fahrzeug wird nur einmal aufgenommen')
    expect(held).not.toHaveTextContent('Schon im Lager')
    expect(within(held).getByRole('link', { name: 'Im Lager zeigen' })).toHaveAttribute('href', '/stock/si-313')
    expect(within(held).queryByRole('button')).not.toBeInTheDocument()
    expect(within(hits).getAllByRole('button')).toHaveLength(1)

    await wait(450)
    expect(identifications()).toHaveLength(0)
  })

  it('a car of the register the Betrieb holds is a line «Im Lager», not a hit to pick', async () => {
    const user = userEvent.setup()
    install({ register: [KODIAQ], heldByVehicle: [KODIAQ_HELD] })
    const { overlay, field } = await openOccasion(user)

    await user.type(field, 'kodiaq')
    const hits = await within(overlay).findByRole('list', { name: 'Treffer' })
    expect(within(overlay).getByText('1 Treffer')).toBeInTheDocument()
    expect(within(hits).getByTestId('stock-intake-in-stock')).toHaveTextContent('Škoda Kodiaq 2.0 TDI StyleIm Lager: S-000296 Im Lager zeigen')
    expect(within(hits).queryByTestId('stock-intake-held')).not.toBeInTheDocument()
    expect(within(hits).queryByRole('button')).not.toBeInTheDocument()
  })

  it('the amber warning is for the very car a whole identifier names; another held car beside it stays a plain line', async () => {
    const user = userEvent.setup()
    // The whole VIN names the Golf in stock; the stock search also lists a second car.
    const OTHER = { ...GOLF_IN_STOCK, id: 'si-314', stockNumber: 'S-000314', vehicleLabel: 'VW Golf Variant', vin: 'WVWZZZCDZLW000001', vehicleId: 'veh-other' }
    install({ stock: [GOLF_IN_STOCK, OTHER] })
    const { overlay, field } = await openOccasion(user)

    await user.type(field, GOLF_IN_STOCK.vin)
    const hits = await within(overlay).findByRole('list', { name: 'Treffer' })
    const warning = within(hits).getByTestId('stock-intake-held')
    expect(warning).toHaveTextContent('VW Golf 1.5 TSI Life')
    expect(warning).toHaveTextContent('Schon im Lager als S-000313, aufgenommen am 01.12.2026. Ein Fahrzeug wird nur einmal aufgenommen.')
    expect(within(warning).getByRole('link', { name: 'Im Lager zeigen' })).toHaveAttribute('href', '/stock/si-313')
    expect(within(hits).getByTestId('stock-intake-in-stock')).toHaveTextContent('VW Golf VariantIm Lager: S-000314')
  })

  it('picking a hit puts its VIN into the field and identifies the car once', async () => {
    const user = userEvent.setup()
    const { identifications } = install({ register: [MAZDA] })
    const { overlay, field } = await openOccasion(user)

    await user.type(field, 'mazda')
    await user.click(await within(overlay).findByRole('button', { name: /Mazda CX-30/ }))

    expect(field).toHaveValue(MAZDA_VIN)
    await waitFor(() => expect(identifications()).toHaveLength(1))
    expect(identifications()[0].params.get('q')).toBe(MAZDA_VIN)
    expect(await within(overlay).findByTestId('identification-result')).toBeInTheDocument()
    await wait(450)
    expect(identifications()).toHaveLength(1)
  })

  it('a whole VIN is looked up by itself, exactly once; a Kontrollschild only on Enter', async () => {
    const user = userEvent.setup()
    const { identifications } = install()
    const { field } = await openOccasion(user)

    await user.type(field, MAZDA_VIN.slice(0, 16))
    await wait(450)
    expect(identifications()).toHaveLength(0)
    await user.type(field, MAZDA_VIN.slice(16))
    await waitFor(() => expect(identifications()).toHaveLength(1))
    await wait(450)
    expect(identifications()).toHaveLength(1)

    await user.clear(field)
    await user.type(field, 'ZH 615 230')
    await wait(450)
    expect(identifications()).toHaveLength(1)
    await user.keyboard('{Enter}')
    await waitFor(() => expect(identifications()).toHaveLength(2))
    expect(identifications()[1].params.get('q')).toBe('ZH 615 230')
  })

  it('a Stammnummer of nine digits is looked up by itself, exactly once', async () => {
    const user = userEvent.setup()
    const { identifications } = install()
    const { field } = await openOccasion(user)

    await user.type(field, '451.287.903')
    await waitFor(() => expect(identifications()).toHaveLength(1))
    await wait(450)
    expect(identifications()).toHaveLength(1)
  })

  it('says when nothing is found, and still offers the configuration by hand', async () => {
    const user = userEvent.setup()
    const { identifications } = install()
    const { overlay, field } = await openOccasion(user)

    await user.type(field, 'trabant')
    // Only our own data was asked so far: it says so, and what asks auto-i-dat (answer 12).
    expect(await within(overlay).findByRole('status')).toHaveTextContent(
      'Bei uns nichts gefunden. Mit der ganzen VIN, der Stammnummer oder dem Kontrollschild fragen wir auto-i-dat.',
    )
    // Plain muted words, never the warning's amber surface: that is for the very car named.
    const nothing = within(overlay).getByRole('status')
    expect(nothing.getAttribute('style') ?? '').not.toMatch(/background|border/)
    expect(nothing).toHaveStyle({ color: 'var(--mantine-color-dimmed)' })
    expect(within(overlay).queryByTestId('stock-intake-held')).not.toBeInTheDocument()
    expect(within(overlay).queryByRole('list', { name: 'Treffer' })).not.toBeInTheDocument()
    expect(within(overlay).getByRole('button', { name: i18n.t('configurator.find.manual') })).toBeInTheDocument()
    expect(identifications()).toHaveLength(0)
  })

  it('«Im Lager zeigen» leaves the take-in for that car\'s page, asking first because something was typed', async () => {
    const user = userEvent.setup()
    install({ stock: [GOLF_IN_STOCK] })
    const { overlay, field } = await openOccasion(user)

    await user.type(field, 'golf')
    await user.click(await within(overlay).findByRole('link', { name: 'Im Lager zeigen' }))
    expect(screen.getByTestId('path')).toHaveTextContent('/stock')
    await user.click(await screen.findByRole('button', { name: i18n.t('common.discardQuestion.discard') }))

    await waitFor(() => expect(screen.getByTestId('path')).toHaveTextContent('/stock/si-313'))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
  })

  // Review of KAN-1263: a whole identifier of a car the Betrieb holds is that car and nothing else —
  // our own data answers before auto-i-dat is asked, and a held car is never identified or started.
  it('a whole VIN the Betrieb holds only through its configuration is the amber card: no look-up, no hit to pick, no start', async () => {
    const user = userEvent.setup()
    const { backend, identifications } = install({ heldByIdentifier: (q) => (q === MAZDA_VIN ? [MAZDA_HELD] : []) })
    const { overlay, field } = await openOccasion(user)

    await user.type(field, MAZDA_VIN)
    const hits = await within(overlay).findByRole('list', { name: 'Treffer' })
    const held = within(hits).getByTestId('stock-intake-held')
    expect(held).toHaveTextContent('Mazda CX-30 2.0 e-Skyactiv G')
    expect(held).toHaveTextContent('Schon im Lager als S-000400, aufgenommen am 18.12.2026.')
    expect(within(hits).queryByRole('button')).not.toBeInTheDocument()
    expect(backend.callsTo(/^\/inventory\/stock-items\/held$/, 'GET').some((call) => call.params.get('q') === MAZDA_VIN)).toBe(true)

    // Neither the pause, nor Enter, nor «Identifizieren» asks auto-i-dat about it.
    await wait(700)
    await user.keyboard('{Enter}')
    await user.click(within(overlay).getByRole('button', { name: i18n.t('configurator.identify.submit') }))
    await wait(700)
    expect(identifications()).toHaveLength(0)
    expect(within(overlay).queryByTestId('identification-result')).not.toBeInTheDocument()
    expect(within(overlay).getByTestId('stock-intake-held')).toBeInTheDocument()
  })

  it('Enter on a Kontrollschild of a car the Betrieb holds shows that car and asks auto-i-dat nothing', async () => {
    const user = userEvent.setup()
    const { identifications } = install({ heldByIdentifier: (q) => (q === 'ZH 615 230' ? [MAZDA_HELD] : []) })
    const { overlay, field } = await openOccasion(user)

    // Enter at once, before our own data has answered: the look-up waits for that answer.
    await user.type(field, 'ZH 615 230{Enter}')
    expect(await within(overlay).findByTestId('stock-intake-held')).toHaveTextContent('Schon im Lager als S-000400')
    await wait(700)
    expect(identifications()).toHaveLength(0)
    expect(within(overlay).queryByTestId('identification-result')).not.toBeInTheDocument()
  })

  it('an identification shown for another car leaves the screen once the text names a car the Betrieb holds', async () => {
    const user = userEvent.setup()
    const { identifications } = install({ heldByIdentifier: (q) => (q === MAZDA_VIN ? [MAZDA_HELD] : []) })
    const { overlay, field } = await openOccasion(user)

    await user.type(field, KODIAQ.vin)
    expect(await within(overlay).findByTestId('identification-result')).toBeInTheDocument()
    expect(identifications()).toHaveLength(1)

    await user.clear(field)
    await user.type(field, MAZDA_VIN)
    expect(await within(overlay).findByTestId('stock-intake-held')).toBeInTheDocument()
    expect(within(overlay).queryByTestId('identification-result')).not.toBeInTheDocument()
    await wait(700)
    expect(identifications()).toHaveLength(1)
  })

  it('Enter before our own data answered still looks a free Kontrollschild up, once', async () => {
    const user = userEvent.setup()
    const { identifications } = install()
    const { field } = await openOccasion(user)

    await user.type(field, 'ZH 615 230{Enter}')
    await waitFor(() => expect(identifications()).toHaveLength(1))
    expect(identifications()[0].params.get('q')).toBe('ZH 615 230')
    await wait(700)
    expect(identifications()).toHaveLength(1)
  })

  it('looks a whole VIN up all the same when our own «held» read fails: the server\'s refusal stays the safety net', async () => {
    const user = userEvent.setup()
    const { identifications } = install({ heldReadFails: true })
    const { field } = await openOccasion(user)

    await user.type(field, MAZDA_VIN)
    await waitFor(() => expect(identifications()).toHaveLength(1))
    await wait(700)
    expect(identifications()).toHaveLength(1)
  })

  // Review 2 of KAN-1263: a new configuration takes the whole VIN in the field with it, so a held
  // car's VIN must not reach one by hand or through the catalogue either.
  it('with a held car named, neither «Manuell konfigurieren» nor the catalogue is offered; both return once the text changes', async () => {
    const user = userEvent.setup()
    install({ heldByIdentifier: (q) => (q === MAZDA_VIN ? [MAZDA_HELD] : []) })
    const { overlay, field } = await openOccasion(user)
    const manual = () => within(overlay).queryByRole('button', { name: i18n.t('configurator.find.manual') })
    const catalogue = () => within(overlay).getByText(i18n.t('configurator.find.browse'))
    expect(manual()).toBeInTheDocument()
    expect(catalogue()).toBeVisible()

    await user.type(field, MAZDA_VIN)
    expect(await within(overlay).findByTestId('stock-intake-held')).toBeInTheDocument()
    expect(manual()).not.toBeInTheDocument()
    expect(catalogue()).not.toBeVisible()
    expect(within(overlay).getByTestId('stock-intake-new-configuration')).not.toBeVisible()

    await user.type(field, '{Backspace}')
    await waitFor(() => expect(manual()).toBeInTheDocument())
    expect(catalogue()).toBeVisible()
    await waitFor(() => expect(within(overlay).queryByTestId('stock-intake-held')).not.toBeInTheDocument())
  })

  it('a whole VIN is offered no new configuration before our own data answered, held or not', async () => {
    const user = userEvent.setup()
    install({ heldByIdentifier: (q) => (q === MAZDA_VIN ? [MAZDA_HELD] : []) })
    const { overlay, field } = await openOccasion(user)

    await user.type(field, MAZDA_VIN)
    // At once, inside the search's pause: the answer is not in yet.
    expect(within(overlay).queryByTestId('stock-intake-held')).not.toBeInTheDocument()
    expect(within(overlay).queryByRole('button', { name: i18n.t('configurator.find.manual') })).not.toBeInTheDocument()
    expect(within(overlay).getByText(i18n.t('configurator.find.browse'))).not.toBeVisible()
  })

  it('a whole VIN the Betrieb does not hold still rides into a configuration by hand', async () => {
    const user = userEvent.setup()
    const { identifications } = install()
    const { overlay, field } = await openOccasion(user)

    await user.type(field, MAZDA_VIN)
    await waitFor(() => expect(identifications()).toHaveLength(1))
    await user.click(await within(overlay).findByRole('button', { name: i18n.t('configurator.find.manual') }))
    expect(await within(overlay).findByDisplayValue(MAZDA_VIN)).toBeInTheDocument()
    expect(within(overlay).queryByLabelText(i18n.t('stockIntake.search.label'), { exact: false })).not.toBeInTheDocument()
  })

  // KAN-1169 (Anto, 24.12.2026): the Betrieb's own plate lookups under the empty field, in both ways in.
  const LOOKED_UP = { plate: 'ZH615230', brandName: 'Mazda', modelDescription: 'CX-30', lookedUpAt: '2026-12-22T10:00:00Z' }
  const lookups = (overlay: HTMLElement) => within(overlay).queryByRole('list', { name: 'Zuletzt abgefragte Kontrollschilder' })

  it('the plates the Betrieb looked up stand under the empty field, and a click looks one up once our own data has answered', async () => {
    const user = userEvent.setup()
    const { identifications } = install({ plateLookups: [LOOKED_UP] })
    const { overlay, field } = await openOccasion(user)

    await waitFor(() => expect(lookups(overlay)).toBeInTheDocument())
    const line = within(lookups(overlay)!).getByRole('button', { name: 'ZH 615230 Mazda CX-30 22.12.2026' })
    expect(identifications()).toHaveLength(0)

    await user.click(line)
    expect(field).toHaveValue('ZH 615230')
    expect(lookups(overlay)).not.toBeInTheDocument()
    await waitFor(() => expect(identifications()).toHaveLength(1))
    expect(identifications()[0].params.get('q')).toBe('ZH 615230')
    await wait(700)
    expect(identifications()).toHaveLength(1)
  })

  it('a listed plate of a car the Betrieb holds shows that car, as typed, and is not looked up', async () => {
    const user = userEvent.setup()
    const { identifications } = install({ plateLookups: [LOOKED_UP], heldByIdentifier: (q) => (q === 'ZH 615230' ? [MAZDA_HELD] : []) })
    const { overlay } = await openOccasion(user)
    await waitFor(() => expect(lookups(overlay)).toBeInTheDocument())

    await user.click(within(lookups(overlay)!).getByRole('button'))
    expect(await within(overlay).findByTestId('stock-intake-held')).toHaveTextContent('Schon im Lager als S-000400')
    await wait(700)
    expect(identifications()).toHaveLength(0)
  })

  it('«Neuwagen» shows the same list under its field', async () => {
    const user = userEvent.setup()
    install({ plateLookups: [LOOKED_UP] })
    renderWithProviders(<AddToPipelineButton />, { route: '/stock' })
    await user.click(screen.getByRole('button', { name: i18n.t('stockList.newStockItem') }))
    const overlay = await screen.findByRole('dialog')

    await waitFor(() => expect(lookups(overlay)).toBeInTheDocument())
  })
})
