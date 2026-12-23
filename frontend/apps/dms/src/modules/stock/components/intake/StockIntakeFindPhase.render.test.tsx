// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest'
import { useLocation } from 'react-router-dom'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../../i18n'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { installFakeBackend, type FakeRoute } from '../../../../test/fakeBackend'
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

const page = (items: unknown[]) => ({ items, nextCursor: null, total: items.length, totalIsEstimate: false })

interface OwnData {
  stock?: unknown[]
  register?: unknown[]
  resolved?: unknown
  heldByVehicle?: unknown[]
  heldByIdentifier?: unknown[]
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
      handler: (req) => ({ items: req.params.has('vehicleId') ? (own.heldByVehicle ?? []) : (own.heldByIdentifier ?? []) }),
    },
    { method: 'GET', match: /^\/vehicle-identification$/, handler: () => identification({ kind: 'vin', matchMethod: 'vin' }) },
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
    // The car in stock is that car: amber, with the way to it, and no button to pick it.
    const held = within(hits).getByTestId('stock-intake-held')
    expect(held).toHaveTextContent('VW Golf 1.5 TSI Life')
    expect(held).toHaveTextContent('Schon im Lager als S-000313, aufgenommen am 01.12.2026. Ein Fahrzeug wird nur einmal aufgenommen.')
    expect(within(held).getByRole('link', { name: 'Im Lager zeigen' })).toHaveAttribute('href', '/stock/si-313')
    expect(within(held).queryByRole('button')).not.toBeInTheDocument()
    expect(within(hits).getAllByRole('button')).toHaveLength(1)

    await wait(450)
    expect(identifications()).toHaveLength(0)
  })

  it('a car of the register the Betrieb holds is the amber card, not a hit to pick', async () => {
    const user = userEvent.setup()
    install({ register: [KODIAQ], heldByVehicle: [KODIAQ_HELD] })
    const { overlay, field } = await openOccasion(user)

    await user.type(field, 'kodiaq')
    const hits = await within(overlay).findByRole('list', { name: 'Treffer' })
    expect(within(overlay).getByText('1 Treffer')).toBeInTheDocument()
    expect(within(hits).getByTestId('stock-intake-held')).toHaveTextContent('Schon im Lager als S-000296, aufgenommen am 30.10.2026.')
    expect(within(hits).queryByRole('button')).not.toBeInTheDocument()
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
    expect(await within(overlay).findByRole('status')).toHaveTextContent('Zu «trabant» nichts gefunden.')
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
})
