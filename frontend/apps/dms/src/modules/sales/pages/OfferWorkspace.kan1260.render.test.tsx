// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend, status, type FakeRoute } from '../../../test/fakeBackend'
import { contact } from '../../../test/fixtures'
import { configurationRead } from '../../vehicle/test/configuratorFixtures'
import { nameValuationCar } from '../../valuation/test/nameValuationCar'
import { formatCurrencyChf } from '../../../shared/format'
import type { ConfigurationRead, SalesOfferRead, ValuationRead } from '../../../api/types'
import { OfferWorkspacePage } from './OfferWorkspacePage'

// KAN-1260 (ADR-380 (2); Anto, 22.12.2026): the offer's parts in any order.
// 1. Above the cards a row of tiles — contact, vehicle, pricing, trade-in — each open or done from
//    the server's `containers`, a done one naming what was chosen, a click jumping to its card.
// 2. The bar names each open part as a link to its card; the trade-in is «Freiwillig» and never
//    holds «Offerte generieren» back.
// 3. A valuation attached to an offer without a contact brings its contact (the offer's own PATCH,
//    after the attach); an offer with a contact keeps it, and the card says in whose name the
//    valuation is.

// The configurator is the vehicle module's (its own tests); a stand-in commits the configuration
// «Identifizieren und bewerten» would give, as ServiceOrderCreateDialog's test does (KAN-862).
vi.mock('../../vehicle', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../vehicle')>()
  function StandInOverlay(props: { onCommitted: (configuration: ConfigurationRead) => void | Promise<void> }) {
    return (
      <section aria-label="configurator">
        <button type="button" onClick={() => void props.onCommitted(TRADE_IN_CONFIGURATION)}>commit trade-in car</button>
      </section>
    )
  }
  return { ...actual, ConfiguratorOverlay: StandInOverlay }
})

const TRADE_IN_CONFIGURATION = configurationRead({
  id: 'configuration-7', mode: 'record', vin: 'WVWZZZ1KZAW654321', brandDisplayName: 'VW', modelGroupName: 'Golf',
  variantName: '1.5 TSI', mileageKm: 42000, firstRegistrationDate: '2019-03-01',
})

type Containers = NonNullable<SalesOfferRead['containers']>
type PartId = 'contact' | 'vehicle' | 'pricing' | 'trade_in'
const PARTS: PartId[] = ['contact', 'vehicle', 'pricing', 'trade_in']
const REQUIRED: PartId[] = ['contact', 'vehicle', 'pricing']

/** The server's container states: the parts in `done` complete, the trade-in optional. */
const containersWith = (done: PartId[]): Containers => [
  ...REQUIRED.map((id) => ({ id, requirement: 'required' as const, status: done.includes(id) ? ('complete' as const) : ('not_started' as const) })),
  { id: 'trade_in', requirement: 'optional', status: done.includes('trade_in') ? 'complete' : 'not_started' },
  { id: 'leasing', requirement: 'optional', status: 'not_started' },
]

const offerAt = (version: number, overrides: Partial<SalesOfferRead> = {}): SalesOfferRead => ({
  id: 'o1',
  offerNumber: 'ANG-2026-0327',
  status: 'draft',
  contactId: 'cust-1',
  contactLabel: 'Hans Muster',
  contactLocality: null,
  vehicleSource: 'stock',
  stockItemId: 'st-1',
  vehicleLabel: 'Skoda Octavia 2.0 TDI',
  manualVehicleCondition: null,
  manualBasePrice: null,
  leasingDownPayment: null,
  leasingTermMonths: null,
  leasingKmPerYear: null,
  basePrice: '30000.00',
  optionsTotal: null,
  listPrice: '30000.00',
  accessoriesTotal: null,
  totalBeforeDiscount: '30000.00',
  discountType: 'amount',
  discountValue: null,
  discountAmount: null,
  grossPrice: '30000.00',
  costBasis: null,
  margin: null,
  vehicleSnapshotFrozenAt: '2026-09-17T00:00:00Z',
  tradeInVehicleId: null,
  tradeInLabel: null,
  tradeInVin: null,
  tradeInValuationId: null,
  tradeInValue: null,
  tradeInPurchasePrice: null,
  payable: null,
  cancelledReason: null,
  copiedFromOfferId: null,
  containers: containersWith(REQUIRED),
  vehicleCondition: 'new',
  version,
  createdAt: '2026-02-01T00:00:00Z',
  updatedAt: '2026-02-01T00:00:00Z',
  ...overrides,
})

/** What an offer looks like while a part is still open: the fact the part holds is not there. */
const offerWithDone = (done: PartId[]): SalesOfferRead =>
  offerAt(1, {
    containers: containersWith(done),
    ...(done.includes('contact') ? {} : { contactId: null, contactLabel: null }),
    ...(done.includes('vehicle') ? {} : { vehicleSource: null, stockItemId: null, vehicleLabel: null, vehicleSnapshotFrozenAt: null }),
    ...(done.includes('pricing') ? {} : { basePrice: null, listPrice: null, totalBeforeDiscount: null, grossPrice: null }),
    ...(done.includes('trade_in') ? TRADE_IN : {}),
  })

const TRADE_IN: Partial<SalesOfferRead> = {
  tradeInVehicleId: null,
  tradeInLabel: 'VW Golf 1.5 TSI',
  tradeInVin: 'WVWZZZ1KZAW654321',
  tradeInValuationId: 'val-42',
  tradeInValue: '12000.00',
  tradeInPurchasePrice: '12000.00',
  payable: '18000.00',
}

// Only the fields the trade-in card reads; the page never renders the rest.
const valuation = (overrides: Partial<ValuationRead> = {}) =>
  ({ id: 'val-42', valuationNumber: 'V-000042', source: 'manual', finalOffer: '12000.00', status: 'valid', contactId: null, contactLabel: null, createdAt: '2026-11-03T09:00:00Z', ...overrides }) as ValuationRead

const shared: FakeRoute[] = [
  { match: /^\/integrations\/capabilities\//, handler: () => ({ capabilityCode: 'x', granted: true }) },
  { method: 'GET', match: /^\/sales\/offers\/o1\/line-items$/, handler: () => ({ items: [] }) },
  { match: /^\/contacts\/cust-1$/, handler: () => contact({ id: 'cust-1', firstName: 'Hans', lastName: 'Muster' }) },
  { match: /^\/contacts\/cust-2$/, handler: () => contact({ id: 'cust-2', firstName: 'Petra', lastName: 'Muster' }) },
]

function installOffer(offer: SalesOfferRead, routes: FakeRoute[] = []) {
  return installFakeBackend([...routes, { method: 'GET', match: /^\/sales\/offers\/o1$/, handler: () => offer }, ...shared])
}

function renderWorkspace() {
  return renderWithProviders(
    <Routes>
      <Route path="/sales/offers/:id" element={<OfferWorkspacePage />} />
    </Routes>,
    { route: '/sales/offers/o1' },
  )
}

const k = (key: string, options?: Record<string, unknown>) => i18n.t(key, options) as string
const partName = (id: PartId) => k(`offerContainers.${id === 'trade_in' ? 'tradeIn' : id}`)

const generateButton = () => screen.getByRole('button', { name: k('offerWorkspace.continue') })
const processBar = () => generateButton().closest('[data-process-bar]') as HTMLElement
const tileRow = () => screen.findByRole('navigation', { name: k('offerWorkspace.part.rowLabel') })
const tile = (row: HTMLElement, id: PartId) => row.querySelector<HTMLElement>(`[data-part="${id}"]`)!
const card = (id: PartId) => document.querySelector<HTMLElement>(`[data-offer-part="${id}"]`)!
const tradeInNote = () => screen.queryByTestId('trade-in-other-contact')

/** Every subset of the four parts (16): the page reads states, so a subset stands for every
 * order that leads to it. */
const SUBSETS: PartId[][] = Array.from({ length: 16 }, (_, bits) => PARTS.filter((_part, index) => bits & (1 << index)))

describe('OfferWorkspace — the parts of an offer in any order (KAN-1260, ADR-380 (2))', () => {
  it.each(SUBSETS.map((done) => [done.join('+') || 'none', done] as const))(
    'done: %s — the tiles say where each part stands, and the bar links exactly the open ones',
    async (_name, done) => {
      installOffer(offerWithDone(done), [{ match: /^\/valuations\/val-42$/, handler: () => valuation() }])
      renderWorkspace()

      const row = await tileRow()
      const tiles = [...row.querySelectorAll<HTMLElement>('[data-part]')]
      expect(tiles.map((t) => t.tagName)).toEqual(['BUTTON', 'BUTTON', 'BUTTON', 'BUTTON'])
      expect(tiles.map((t) => t.getAttribute('data-part'))).toEqual(PARTS)
      expect(tiles.map((t) => t.getAttribute('data-part-state'))).toEqual([
        ...REQUIRED.map((id) => (done.includes(id) ? 'done' : 'open')),
        // The trade-in is done or «Freiwillig», never open: it never holds the offer back.
        done.includes('trade_in') ? 'done' : 'optional',
      ])
      // The row is above the cards.
      expect(row.compareDocumentPosition(card('contact')) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()

      const open = REQUIRED.filter((id) => !done.includes(id))
      if (open.length === 0) {
        await waitFor(() => expect(generateButton()).toHaveAttribute('data-ready', 'true'))
        expect(screen.queryByTestId('offer-open-parts')).not.toBeInTheDocument()
      } else {
        const openParts = within(processBar()).getByTestId('offer-open-parts')
        expect(openParts.textContent).toBe(`${k('offerWorkspace.stillOpen')}: ${open.map(partName).join(', ')}`)
        expect(within(openParts).getAllByRole('button').map((b) => b.textContent)).toEqual(open.map(partName))
        expect(generateButton()).toHaveAttribute('data-ready', 'false')
      }
    },
  )

  it('a part the server did not report counts by what it is: contact, vehicle and pricing open, the trade-in «Freiwillig»', async () => {
    installOffer(offerAt(1, { containers: [] }))
    renderWorkspace()

    const row = await tileRow()
    expect(PARTS.map((id) => tile(row, id).getAttribute('data-part-state'))).toEqual(['open', 'open', 'open', 'optional'])
    expect(tile(row, 'trade_in').querySelector('[data-part-detail]')?.textContent).toBe(k('offerWorkspace.part.optional'))
  })

  it('the trade-in first: its tile is done and names the car, the other three are open, and the bar never names it', async () => {
    installOffer(offerWithDone(['trade_in']), [{ match: /^\/valuations\/val-42$/, handler: () => valuation() }])
    renderWorkspace()

    const row = await tileRow()
    expect(PARTS.map((id) => tile(row, id).getAttribute('data-part-state'))).toEqual(['open', 'open', 'open', 'done'])
    expect(tile(row, 'trade_in')).toHaveTextContent('VW Golf 1.5 TSI')
    const openParts = within(processBar()).getByTestId('offer-open-parts')
    expect(within(openParts).getAllByRole('button').map((b) => b.textContent)).toEqual(REQUIRED.map(partName))
    expect(processBar().textContent).not.toContain(partName('trade_in'))

    // Pressed early, the red sentence does not name it either.
    await userEvent.click(generateButton())
    const alert = await within(processBar()).findByRole('alert')
    expect(alert.textContent).toContain(k('offerWorkspace.missing'))
    expect(alert.textContent).not.toContain(partName('trade_in'))
  })

  it('a trade-in left out does not hold «Offerte generieren» back', async () => {
    installOffer(offerWithDone(REQUIRED))
    renderWorkspace()

    const row = await tileRow()
    expect(tile(row, 'trade_in')).toHaveAttribute('data-part-state', 'optional')
    await waitFor(() => expect(generateButton()).toHaveAttribute('data-ready', 'true'))
    expect(processBar().textContent).not.toContain(partName('trade_in'))
  })

  it('a done tile names what was chosen; the trade-in says «Freiwillig» while none is attached', async () => {
    installOffer(offerWithDone(REQUIRED))
    renderWorkspace()

    const row = await tileRow()
    const detail = (id: PartId) => tile(row, id).querySelector('[data-part-detail]')?.textContent ?? null
    expect(PARTS.map((id) => within(tile(row, id)).getByText(partName(id)).textContent)).toEqual(PARTS.map(partName))
    expect(detail('contact')).toBe('Hans Muster')
    expect(detail('vehicle')).toBe('Skoda Octavia 2.0 TDI')
    expect(detail('pricing')).toBe(formatCurrencyChf(30000))
    expect(detail('trade_in')).toBe(k('offerWorkspace.part.optional'))
    expect(k('offerWorkspace.part.optional')).toBe('Freiwillig')
    // What a screen reader hears: the name, what was chosen, the state.
    expect(tile(row, 'contact')).toHaveAccessibleName(`${partName('contact')}: Hans Muster, ${k('offerWorkspace.part.done')}`)
    expect(tile(row, 'trade_in')).toHaveAccessibleName(`${partName('trade_in')}: ${k('offerWorkspace.part.optional')}`)
  })

  it('an open tile names its part only, and an attached trade-in names its car', async () => {
    installOffer(offerWithDone(['trade_in']), [{ match: /^\/valuations\/val-42$/, handler: () => valuation() }])
    renderWorkspace()

    const row = await tileRow()
    const detail = (id: PartId) => tile(row, id).querySelector('[data-part-detail]')?.textContent ?? null
    expect(REQUIRED.map(detail)).toEqual([null, null, null])
    expect(detail('trade_in')).toBe('VW Golf 1.5 TSI')
    expect(tile(row, 'vehicle')).toHaveAccessibleName(`${partName('vehicle')}: ${k('offerWorkspace.part.open')}`)
  })

  it('a tile takes the user to its card, whichever it is', async () => {
    const user = userEvent.setup()
    installOffer(offerWithDone(['contact']))
    renderWorkspace()

    const row = await tileRow()
    for (const id of ['vehicle', 'trade_in', 'pricing', 'contact'] as const) {
      await user.click(tile(row, id))
      expect(card(id).contains(document.activeElement)).toBe(true)
      for (const other of PARTS.filter((p) => p !== id)) expect(card(other).contains(document.activeElement)).toBe(false)
    }
  })

  it('an open part named in the bar is a link to its card; the main button is never disabled, and an early press keeps the links', async () => {
    const user = userEvent.setup()
    installOffer(offerWithDone(['contact']))
    renderWorkspace()

    await tileRow()
    const links = () => within(within(processBar()).getByTestId('offer-open-parts'))
    expect(generateButton()).toBeEnabled()

    await user.click(links().getByRole('button', { name: partName('pricing') }))
    expect(card('pricing').contains(document.activeElement)).toBe(true)
    await user.click(links().getByRole('button', { name: partName('vehicle') }))
    expect(card('vehicle').contains(document.activeElement)).toBe(true)
    expect(within(processBar()).queryByRole('alert')).not.toBeInTheDocument()

    // Pressed too early: the words turn into an alert, still made of the links, and open no review.
    await user.click(generateButton())
    const alert = await within(processBar()).findByRole('alert')
    const pressed = within(alert).getByTestId('offer-open-parts')
    expect(pressed.textContent).toBe(`${k('offerWorkspace.missing')}: ${partName('vehicle')}, ${partName('pricing')}`)
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(generateButton()).toBeEnabled()
    // The press went to the first open part; a link in the alert still goes to its own.
    expect(card('vehicle').contains(document.activeElement)).toBe(true)
    await user.click(within(pressed).getByRole('button', { name: partName('pricing') }))
    expect(card('pricing').contains(document.activeElement)).toBe(true)
  })
})

describe('OfferWorkspace — in whose name the trade-in valuation is (KAN-1260)', () => {
  const attached = (overrides: Partial<SalesOfferRead> = {}) =>
    offerAt(1, { ...TRADE_IN, containers: containersWith([...REQUIRED, 'trade_in']), ...overrides })
  const valuationRoute = (overrides: Partial<ValuationRead>): FakeRoute => ({ match: /^\/valuations\/val-42$/, handler: () => valuation(overrides) })
  /** The valuation has been read: its source marker is on the card. */
  const valuationShown = async () => within(await tileRow().then(() => card('trade_in'))).findByText(k('valuationSource.manual'))

  it('says so when the valuation is in another contact’s name than the offer’s', async () => {
    installOffer(attached(), [valuationRoute({ contactId: 'cust-2', contactLabel: 'Petra Muster' })])
    renderWorkspace()

    const note = await screen.findByTestId('trade-in-other-contact')
    expect(card('trade_in').contains(note)).toBe(true)
    expect(note.textContent).toBe(k('offerWorkspace.tradeIn.valuationOtherContact', { name: 'Petra Muster' }))
    expect(note.textContent).toContain('Petra Muster')
    // The offer keeps its own customer.
    expect(within(card('contact')).getByText('Hans Muster')).toBeInTheDocument()
  })

  it('says nothing when the valuation is in the offer’s own contact’s name', async () => {
    installOffer(attached(), [valuationRoute({ contactId: 'cust-1', contactLabel: 'Hans Muster' })])
    renderWorkspace()

    await valuationShown()
    expect(tradeInNote()).not.toBeInTheDocument()
  })

  it('says nothing when the valuation names no contact', async () => {
    installOffer(attached(), [valuationRoute({ contactId: null, contactLabel: null })])
    renderWorkspace()

    await valuationShown()
    expect(tradeInNote()).not.toBeInTheDocument()
  })

  it('says nothing on an offer without a contact', async () => {
    installOffer(attached({ contactId: null, contactLabel: null, containers: containersWith(['vehicle', 'pricing', 'trade_in']) }), [
      valuationRoute({ contactId: 'cust-2', contactLabel: 'Petra Muster' }),
    ])
    renderWorkspace()

    await valuationShown()
    expect(tradeInNote()).not.toBeInTheDocument()
  })
})

describe('OfferWorkspace — a valuation brings its contact to an offer that has none (KAN-1260)', () => {
  /** A backend that keeps the offer: the attach writes the trade-in, the PATCH the contact. */
  function installAttachable(initial: SalesOfferRead, created: Partial<ValuationRead>) {
    let current = initial
    const made = valuation(created)
    return installFakeBackend([
      { method: 'POST', match: /^\/valuations$/, handler: () => ({ __status: 201, body: made }) },
      { method: 'GET', match: /^\/valuations\/val-42$/, handler: () => made },
      {
        method: 'POST',
        match: /^\/sales\/offers\/o1\/trade-in\/valuation$/,
        handler: () => {
          current = { ...current, ...TRADE_IN, version: current.version + 1, containers: (current.containers ?? []).map((c) => (c.id === 'trade_in' ? { ...c, status: 'complete' } : c)) }
          return current
        },
      },
      {
        method: 'PATCH',
        match: /^\/sales\/offers\/o1$/,
        handler: (req) => {
          const body = req.body as { contactId?: string | null }
          current = {
            ...current,
            version: current.version + 1,
            contactId: body.contactId ?? null,
            contactLabel: body.contactId === 'cust-2' ? 'Petra Muster' : null,
            containers: (current.containers ?? []).map((c) => (c.id === 'contact' ? { ...c, status: body.contactId ? 'complete' : 'not_started' } : c)),
          }
          return current
        },
      },
      { method: 'GET', match: /^\/sales\/offers\/o1$/, handler: () => current },
      ...shared,
    ])
  }

  /** «Identifizieren und bewerten», the car found, the valuation made with CHF 12'000. */
  async function valueATradeIn(user: ReturnType<typeof userEvent.setup>) {
    await user.click(await within(card('trade_in')).findByRole('button', { name: k('offerWorkspace.tradeIn.valueWithConfigurator') }))
    await user.click(await screen.findByRole('button', { name: 'commit trade-in car' }))
    const dialog = await screen.findByRole('dialog', { name: k('valuationCreate.title') })
    await user.type(within(dialog).getByLabelText(k('valuationCreate.finalOffer'), { exact: false }), '12000')
    await nameValuationCar(user, dialog)
    await user.click(within(dialog).getByRole('button', { name: k('valuationCreate.submit') }))
  }

  const offerPatches = (backend: ReturnType<typeof installAttachable>) => backend.callsTo(/^\/sales\/offers\/o1$/, 'PATCH')
  const attaches = (backend: ReturnType<typeof installAttachable>) => backend.callsTo(/^\/sales\/offers\/o1\/trade-in\/valuation$/, 'POST')

  it('an offer without a contact takes the valuation’s, with the offer’s own PATCH after the attach', async () => {
    const user = userEvent.setup()
    const backend = installAttachable(offerWithDone(['vehicle', 'pricing']), { contactId: 'cust-2', contactLabel: 'Petra Muster' })
    renderWorkspace()

    const row = await tileRow()
    expect(tile(row, 'contact')).toHaveAttribute('data-part-state', 'open')
    await valueATradeIn(user)

    await waitFor(() => expect(offerPatches(backend)).toHaveLength(1))
    expect(attaches(backend)).toHaveLength(1)
    expect(attaches(backend)[0].body).toEqual({ valuationId: 'val-42' })
    const [patch] = offerPatches(backend)
    expect(patch.body).toEqual({ contactId: 'cust-2' })
    // After the attach, with the version the attach returned.
    expect(backend.calls.indexOf(patch)).toBeGreaterThan(backend.calls.indexOf(attaches(backend)[0]))
    expect(patch.headers.get('If-Match')).toBe('2')

    // The page shows both: the contact and the trade-in are done, nothing is open, no note.
    await waitFor(() => expect(tile(row, 'contact')).toHaveAttribute('data-part-state', 'done'))
    expect(tile(row, 'contact')).toHaveTextContent('Petra Muster')
    expect(tile(row, 'trade_in')).toHaveAttribute('data-part-state', 'done')
    expect(screen.queryByTestId('offer-open-parts')).not.toBeInTheDocument()
    expect(tradeInNote()).not.toBeInTheDocument()
  })

  it('an offer with a contact keeps it: no PATCH, and the card says in whose name the valuation is', async () => {
    const user = userEvent.setup()
    const backend = installAttachable(offerWithDone(REQUIRED), { contactId: 'cust-2', contactLabel: 'Petra Muster' })
    renderWorkspace()

    const row = await tileRow()
    await valueATradeIn(user)

    await waitFor(() => expect(attaches(backend)).toHaveLength(1))
    const note = await screen.findByTestId('trade-in-other-contact')
    expect(note.textContent).toBe(k('offerWorkspace.tradeIn.valuationOtherContact', { name: 'Petra Muster' }))
    expect(offerPatches(backend)).toHaveLength(0)
    expect(tile(row, 'contact')).toHaveTextContent('Hans Muster')
  })

  it('a valuation naming no contact brings none: no PATCH, the contact stays open', async () => {
    const user = userEvent.setup()
    const backend = installAttachable(offerWithDone(['vehicle', 'pricing']), { contactId: null, contactLabel: null })
    renderWorkspace()

    const row = await tileRow()
    await valueATradeIn(user)

    await waitFor(() => expect(tile(row, 'trade_in')).toHaveAttribute('data-part-state', 'done'))
    expect(offerPatches(backend)).toHaveLength(0)
    expect(tile(row, 'contact')).toHaveAttribute('data-part-state', 'open')
  })
})

describe('OfferWorkspace — the valuation the server finds for a VIN brings its contact too (KAN-1260, FR-S-08)', () => {
  type Refusal = ReturnType<typeof status>

  /** A backend that keeps the offer: the VIN form's POST writes the trade-in — with the valuation
   * the server found for the VIN, or none —, the PATCH the contact unless `refusePatch` answers
   * (it sees the body, so it can refuse one contact and take another). The contact search finds
   * Anna Keller, a contact no valuation names. */
  function installVinAttachable(
    initial: SalesOfferRead,
    found: {
      valuationId: string | null
      valuation?: Partial<ValuationRead> | Refusal
      refusePatch?: (body: { contactId?: string | null }) => Refusal | null
    },
  ) {
    let current = initial
    const anna = contact({ id: 'cust-3', contactNumber: 'K-000003', firstName: 'Anna', lastName: 'Keller' })
    const labels: Record<string, string> = { 'cust-2': 'Petra Muster', 'cust-3': 'Anna Keller' }
    return installFakeBackend([
      { method: 'GET', match: /^\/contacts$/, handler: () => ({ items: [anna], nextCursor: null }) },
      { method: 'GET', match: /^\/contacts\/cust-3$/, handler: () => anna },
      {
        method: 'GET',
        match: /^\/valuations\/val-42$/,
        handler: () => (found.valuation && '__status' in found.valuation ? found.valuation : valuation(found.valuation)),
      },
      {
        method: 'POST',
        match: /^\/sales\/offers\/o1\/trade-in$/,
        handler: (req) => {
          const body = req.body as { vin: string; vehicleLabel: string }
          current = {
            ...current,
            ...TRADE_IN,
            tradeInVin: body.vin,
            tradeInLabel: body.vehicleLabel,
            tradeInValuationId: found.valuationId,
            ...(found.valuationId ? {} : { tradeInValue: null, tradeInPurchasePrice: null, payable: null }),
            version: current.version + 1,
            containers: (current.containers ?? []).map((c) => (c.id === 'trade_in' ? { ...c, status: 'complete' } : c)),
          }
          return current
        },
      },
      {
        method: 'PATCH',
        match: /^\/sales\/offers\/o1$/,
        handler: (req) => {
          const body = req.body as { contactId?: string | null }
          const refusal = found.refusePatch?.(body)
          if (refusal) return refusal
          current = {
            ...current,
            version: current.version + 1,
            contactId: body.contactId ?? null,
            contactLabel: body.contactId ? (labels[body.contactId] ?? null) : null,
            containers: (current.containers ?? []).map((c) => (c.id === 'contact' ? { ...c, status: body.contactId ? 'complete' : 'not_started' } : c)),
          }
          return current
        },
      },
      { method: 'GET', match: /^\/sales\/offers\/o1$/, handler: () => current },
      ...shared,
    ])
  }

  /** «Eintauschfahrzeug hinzufügen», the VIN and the label typed, «Speichern». */
  async function addTradeInByVin(user: ReturnType<typeof userEvent.setup>) {
    const tradeIn = within(card('trade_in'))
    await user.click(await tradeIn.findByRole('button', { name: k('offerWorkspace.tradeIn.add') }))
    await user.type(tradeIn.getByLabelText(k('offerWorkspace.tradeIn.vinLabel'), { exact: false }), 'WVWZZZ1KZAW654321')
    await user.type(tradeIn.getByLabelText(k('offerWorkspace.tradeIn.labelLabel'), { exact: false }), 'VW Golf 1.5 TSI')
    await user.click(tradeIn.getByRole('button', { name: k('common.save') }))
  }

  type Backend = ReturnType<typeof installVinAttachable>
  const offerPatches = (backend: Backend) => backend.callsTo(/^\/sales\/offers\/o1$/, 'PATCH')
  const vinPosts = (backend: Backend) => backend.callsTo(/^\/sales\/offers\/o1\/trade-in$/, 'POST')
  const valuationReads = (backend: Backend) => backend.callsTo(/^\/valuations\/val-42$/, 'GET')
  const notTaken = () => screen.queryByTestId('trade-in-contact-not-taken')

  it('an offer without a contact takes the found valuation’s: exactly one PATCH, after the POST', async () => {
    const user = userEvent.setup()
    const backend = installVinAttachable(offerWithDone(['vehicle', 'pricing']), {
      valuationId: 'val-42',
      valuation: { contactId: 'cust-2', contactLabel: 'Petra Muster' },
    })
    renderWorkspace()

    const row = await tileRow()
    expect(tile(row, 'contact')).toHaveAttribute('data-part-state', 'open')
    await addTradeInByVin(user)

    await waitFor(() => expect(offerPatches(backend)).toHaveLength(1))
    expect(vinPosts(backend)).toHaveLength(1)
    expect(vinPosts(backend)[0].body).toEqual({ vin: 'WVWZZZ1KZAW654321', plate: null, canton: null, vehicleLabel: 'VW Golf 1.5 TSI', finalOffer: null })
    const [patch] = offerPatches(backend)
    expect(patch.body).toEqual({ contactId: 'cust-2' })
    // After the POST, with the version the POST returned.
    expect(backend.calls.indexOf(patch)).toBeGreaterThan(backend.calls.indexOf(vinPosts(backend)[0]))
    expect(patch.headers.get('If-Match')).toBe('2')

    await waitFor(() => expect(tile(row, 'contact')).toHaveAttribute('data-part-state', 'done'))
    expect(tile(row, 'contact')).toHaveTextContent('Petra Muster')
    expect(tile(row, 'trade_in')).toHaveAttribute('data-part-state', 'done')
    expect(screen.queryByTestId('offer-open-parts')).not.toBeInTheDocument()
    expect(notTaken()).not.toBeInTheDocument()
    expect(tradeInNote()).not.toBeInTheDocument()
    // Still one: nothing sent it a second time.
    expect(offerPatches(backend)).toHaveLength(1)
  })

  it('an offer with a contact keeps it: no PATCH, and the card says in whose name the valuation is', async () => {
    const user = userEvent.setup()
    const backend = installVinAttachable(offerWithDone(REQUIRED), {
      valuationId: 'val-42',
      valuation: { contactId: 'cust-2', contactLabel: 'Petra Muster' },
    })
    renderWorkspace()

    const row = await tileRow()
    await addTradeInByVin(user)

    await waitFor(() => expect(vinPosts(backend)).toHaveLength(1))
    const note = await screen.findByTestId('trade-in-other-contact')
    expect(note.textContent).toBe(k('offerWorkspace.tradeIn.valuationOtherContact', { name: 'Petra Muster' }))
    expect(offerPatches(backend)).toHaveLength(0)
    expect(tile(row, 'contact')).toHaveTextContent('Hans Muster')
    expect(notTaken()).not.toBeInTheDocument()
  })

  it('a VIN the server finds no valuation for brings no contact: no valuation read, no PATCH', async () => {
    const user = userEvent.setup()
    const backend = installVinAttachable(offerWithDone(['vehicle', 'pricing']), { valuationId: null })
    renderWorkspace()

    const row = await tileRow()
    await addTradeInByVin(user)

    await waitFor(() => expect(tile(row, 'trade_in')).toHaveAttribute('data-part-state', 'done'))
    expect(within(card('trade_in')).getByText('VW Golf 1.5 TSI')).toBeInTheDocument()
    expect(valuationReads(backend)).toHaveLength(0)
    expect(offerPatches(backend)).toHaveLength(0)
    expect(tile(row, 'contact')).toHaveAttribute('data-part-state', 'open')
    expect(notTaken()).not.toBeInTheDocument()
  })

  it('a found valuation naming no contact brings none: no PATCH, the contact stays open', async () => {
    const user = userEvent.setup()
    const backend = installVinAttachable(offerWithDone(['vehicle', 'pricing']), { valuationId: 'val-42', valuation: { contactId: null } })
    renderWorkspace()

    const row = await tileRow()
    await addTradeInByVin(user)

    await waitFor(() => expect(valuationReads(backend).length).toBeGreaterThan(0))
    await within(card('trade_in')).findByText(k('valuationSource.manual'))
    expect(offerPatches(backend)).toHaveLength(0)
    expect(tile(row, 'contact')).toHaveAttribute('data-part-state', 'open')
    expect(notTaken()).not.toBeInTheDocument()
  })

  it('a contact the offer refuses is not taken: the trade-in card says so, the trade-in stays, the contact stays open', async () => {
    const user = userEvent.setup()
    const backend = installVinAttachable(offerWithDone(['vehicle', 'pricing']), {
      valuationId: 'val-42',
      valuation: { contactId: 'cust-2', contactLabel: 'Petra Muster' },
      refusePatch: () =>
        status(409, {
          error: {
            code: 'conflict',
            message: 'Contact K-000002 is marked do-not-contact.',
            details: { reason: 'contact_do_not_contact', contactNumber: 'K-000002' },
          },
        }),
    })
    renderWorkspace()

    const row = await tileRow()
    await addTradeInByVin(user)

    const said = await screen.findByTestId('trade-in-contact-not-taken')
    expect(card('trade_in').contains(said)).toBe(true)
    // The refusal's own reason, in the UI language — never the server's English sentence.
    expect(said.textContent).toBe(k('apiRefusal.reasons.contact_do_not_contact', { contactNumber: 'K-000002' }))
    expect(said.textContent).toContain('K-000002')
    expect(offerPatches(backend)).toHaveLength(1)
    expect(offerPatches(backend)[0].body).toEqual({ contactId: 'cust-2' })

    // The trade-in is attached and shown; the contact is still to be chosen.
    expect(within(card('trade_in')).getByText('VW Golf 1.5 TSI')).toBeInTheDocument()
    await waitFor(() => expect(tile(row, 'trade_in')).toHaveAttribute('data-part-state', 'done'))
    expect(tile(row, 'contact')).toHaveAttribute('data-part-state', 'open')
    expect(within(within(processBar()).getByTestId('offer-open-parts')).getAllByRole('button').map((b) => b.textContent)).toEqual([partName('contact')])
    // Refused once, never retried (the save queue's rule).
    expect(offerPatches(backend)).toHaveLength(1)
    expect(screen.getByTestId('trade-in-contact-not-taken')).toBeInTheDocument()
  })

  it('a refused take-over does not come back when a contact is chosen and taken off again', async () => {
    const user = userEvent.setup()
    const backend = installVinAttachable(offerWithDone(['vehicle', 'pricing']), {
      valuationId: 'val-42',
      valuation: { contactId: 'cust-2', contactLabel: 'Petra Muster' },
      // Only the valuation's contact is refused; another one, and taking it off, are saved.
      refusePatch: (body) =>
        body.contactId === 'cust-2'
          ? status(409, {
              error: {
                code: 'conflict',
                message: 'Contact K-000002 is marked do-not-contact.',
                details: { reason: 'contact_do_not_contact', contactNumber: 'K-000002' },
              },
            })
          : null,
    })
    renderWorkspace()

    const row = await tileRow()
    await addTradeInByVin(user)
    expect(await screen.findByTestId('trade-in-contact-not-taken')).toBeInTheDocument()
    expect(tile(row, 'contact')).toHaveAttribute('data-part-state', 'open')

    // The user chooses another contact in the contact card: said no longer.
    await user.click(within(card('contact')).getByRole('button', { name: k('offerWorkspace.contact.search') }))
    const dialog = await screen.findByRole('dialog', { name: k('offerWorkspace.contact.search') })
    await user.type(within(dialog).getByPlaceholderText(k('offerWorkspace.contact.search')), 'Keller')
    await user.click(await within(dialog).findByText('Anna Keller'))
    await waitFor(() => expect(tile(row, 'contact')).toHaveAttribute('data-part-state', 'done'))
    expect(tile(row, 'contact')).toHaveTextContent('Anna Keller')
    expect(offerPatches(backend).map((call) => call.body)).toEqual([{ contactId: 'cust-2' }, { contactId: 'cust-3' }])
    await waitFor(() => expect(notTaken()).toBeNull())

    // «Kontakt entfernen»: the contact is open again, and the old refusal does not come back.
    expect(k('offerWorkspace.contact.remove')).toBe('Kontakt entfernen')
    await user.click(await within(card('contact')).findByRole('button', { name: k('offerWorkspace.contact.remove') }))
    await waitFor(() => expect(tile(row, 'contact')).toHaveAttribute('data-part-state', 'open'))
    expect(offerPatches(backend)).toHaveLength(3)
    expect(offerPatches(backend)[2].body).toEqual({ contactId: null })
    expect(await within(card('contact')).findByRole('button', { name: k('offerWorkspace.contact.search') })).toBeEnabled()
    // The trade-in is still attached: the card that would say it is the one on screen.
    expect(within(card('trade_in')).getByText('VW Golf 1.5 TSI')).toBeInTheDocument()
    expect(screen.queryByTestId('trade-in-contact-not-taken')).toBeNull()
  })

  it('a refusal that names no reason is said in the card’s own sentence', async () => {
    const user = userEvent.setup()
    installVinAttachable(offerWithDone(['vehicle', 'pricing']), {
      valuationId: 'val-42',
      valuation: { contactId: 'cust-2', contactLabel: 'Petra Muster' },
      refusePatch: () => status(409, { error: { code: 'conflict', message: 'Refused.' } }),
    })
    renderWorkspace()

    const row = await tileRow()
    await addTradeInByVin(user)

    const said = await screen.findByTestId('trade-in-contact-not-taken')
    expect(said.textContent).toBe(k('offerWorkspace.tradeIn.contactNotTaken'))
    expect(within(card('trade_in')).getByText('VW Golf 1.5 TSI')).toBeInTheDocument()
    expect(tile(row, 'contact')).toHaveAttribute('data-part-state', 'open')
  })

  it('a valuation that cannot be read brings no contact: no PATCH, nothing said, the trade-in stands', async () => {
    const user = userEvent.setup()
    const backend = installVinAttachable(offerWithDone(['vehicle', 'pricing']), {
      valuationId: 'val-42',
      valuation: status(404, { error: { code: 'not_found', message: 'Valuation not found.' } }),
    })
    renderWorkspace()

    const row = await tileRow()
    await addTradeInByVin(user)

    // The trade-in is attached; a «not found» sentence here would read as if it were gone.
    expect(await within(card('trade_in')).findByText('VW Golf 1.5 TSI')).toBeInTheDocument()
    expect(screen.queryByTestId('trade-in-contact-not-taken')).toBeNull()
    expect(offerPatches(backend)).toHaveLength(0)
    expect(tile(row, 'contact')).toHaveAttribute('data-part-state', 'open')
  })
})

describe('OfferWorkspace — the trade-in valuation’s date (KAN-1696)', () => {
  const attached = () => offerAt(1, { ...TRADE_IN, containers: containersWith([...REQUIRED, 'trade_in']) })
  const valuationRoute = (overrides: Partial<ValuationRead>): FakeRoute => ({ match: /^\/valuations\/val-42$/, handler: () => valuation(overrides) })

  it('says from which day the valuation is, in the app’s date format', async () => {
    installOffer(attached(), [valuationRoute({ createdAt: '2026-11-03T09:00:00Z' })])
    renderWorkspace()

    await tileRow()
    const said = await within(card('trade_in')).findByText(k('offerWorkspace.tradeIn.fromExistingValuationOn', { date: '03.11.2026' }))
    expect(said).toHaveAttribute('data-testid', 'trade-in-from-valuation')
  })

  it('says the date in French too, and keeps the note about another contact', async () => {
    await i18n.changeLanguage('fr')
    try {
      installOffer(attached(), [valuationRoute({ createdAt: '2026-11-03T09:00:00Z', contactId: 'cust-2', contactLabel: 'Petra Muster' })])
      renderWorkspace()

      const said = await screen.findByTestId('trade-in-from-valuation')
      await waitFor(() => expect(said.textContent).toBe(k('offerWorkspace.tradeIn.fromExistingValuationOn', { date: '03.11.2026' })))
      expect(said.textContent).toContain('03.11.2026')
      expect((await screen.findByTestId('trade-in-other-contact')).textContent).toBe(
        k('offerWorkspace.tradeIn.valuationOtherContact', { name: 'Petra Muster' }),
      )
    } finally {
      await i18n.changeLanguage('de')
    }
  })

  it('a valuation that cannot be read is named without a date', async () => {
    installOffer(attached(), [{ match: /^\/valuations\/val-42$/, handler: () => status(404, { error: { code: 'not_found', message: 'Valuation not found.' } }) }])
    renderWorkspace()

    await tileRow()
    expect((await screen.findByTestId('trade-in-from-valuation')).textContent).toBe(k('offerWorkspace.tradeIn.fromExistingValuation'))
  })
})
