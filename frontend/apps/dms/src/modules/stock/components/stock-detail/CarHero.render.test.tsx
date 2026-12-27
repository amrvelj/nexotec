// @vitest-environment jsdom
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from 'vitest'
import { cleanup, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../../i18n'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { QueryClient } from '@tanstack/react-query'
import { installFakeBackend, status, type FakeRoute } from '../../../../test/fakeBackend'
import { CODED_REFERENCE_ROUTES, configurationRead } from '../../../vehicle/test/configuratorFixtures'
import type { MediaRead, PublishingRead, StockItemRead } from '../../../../api/types'
import { PresentationBoundary } from '@nexotec/ui-kit'
import { CarHero } from './CarHero'
import { CarBadges } from './CarBadges'

// KAN-1265 (Anto's ruling of 21.12.2026): the car page's drawn top — the
// header's badges (the board's three, then today's) and the card under it with
// the photo, six key facts and the sale price box — for a bought car, an
// ordered one, a trade-in and a published one.

const BOUGHT: StockItemRead = {
  id: 'st-1', stockNumber: 'S-000296', vehicleLabel: 'Škoda Kodiaq 2.0 TDI', vin: 'TMBJJ7NS5L8012345', vehicleId: 'veh-1',
  condition: 'used', conditionChangeTargets: [], lifecycleStatus: 'in_stock', reservationState: 'none', bodyStyle: null, exteriorColour: null,
  odometerKm: 74800, firstRegistrationDate: '2021-03-15', basePrice: null, listPrice: '54900.00', effectivePrice: '52900.00',
  notionalInputTaxApplicable: null, notionalInputTaxRate: null, notionalInputTaxAmount: null,
  notionalInputTaxOverridden: false, purchasePrice: '29050.00', purchaseDate: '2026-11-02', purchaseInvoiceRef: null,
  supplierContactId: null, supplierLabel: null, supplierIsVatRegistered: null, orderDate: null, expectedDelivery: null,
  inStockAt: '2026-11-02T10:00:00Z', leftStockAt: null, notForListingAt: null, notForListingBy: null, notForListingByLabel: null, pipelineRef: null, locationId: 'loc-1', locationLabel: 'Zürich',
  daysInStock: 49, valuationRefId: null, valuationRefSource: null, valuationRefAmount: null, valuationRefValuedAt: null,
  configurationId: 'cfg-1', isInvoiceable: true, version: 3, createdAt: '2026-11-01T00:00:00Z', updatedAt: '2026-12-20T09:00:00Z',
}

/** An ordered new car in the pipeline: not bought, no price, no photos, no km. */
const ORDERED: StockItemRead = {
  ...BOUGHT, id: 'st-2', stockNumber: 'S-000314', vehicleLabel: 'VW ID.4 Pro', vin: null, vehicleId: null, condition: 'new',
  lifecycleStatus: 'pipeline', odometerKm: null, firstRegistrationDate: null, listPrice: null, effectivePrice: null,
  purchasePrice: null, purchaseDate: null, inStockAt: null, locationId: null, locationLabel: null, daysInStock: null,
  configurationId: null,
}

const PHOTOS: MediaRead[] = [
  { id: 'm-2', url: 'https://cdn.example.ch/kodiaq-2.jpg', position: 2 },
  { id: 'm-1', url: 'https://cdn.example.ch/kodiaq-1.jpg', position: 1 },
]

function publishing(state: PublishingRead['state'], lastPublishedAt: string | null): PublishingRead {
  return {
    id: 'pub-1', stockItemId: 'st-1', channel: 'autoscout24', state, transmissionStatus: 'transmitted', lastPublishedAt,
    lastAttemptedAt: lastPublishedAt, lastTransmissionError: null, blockingConditions: [], bemerkungen: null,
    haendlerbemerkungen: null, pdfDocumentRef: null, youtubeUrl: null, zusatztitel: null, zustandsbeschreibung: null, version: 1,
  } as PublishingRead
}

type MediaAnswer = MediaRead[] | (() => unknown)

function renderHero(
  item: StockItemRead,
  {
    media = [],
    listing = publishing('not_published', null),
    onChangePrice,
    queryClient,
    readableModules,
    specification,
    configuration,
    presenting = false,
  }: {
    media?: MediaAnswer
    /** The catalogue's specification of variant v1 (its pictures); unanswered routes fail the test. */
    specification?: () => unknown
    /** The configuration's answer; by default a petrol manual car of variant v1. */
    configuration?: () => unknown
    listing?: PublishingRead
    onChangePrice?: () => void
    queryClient?: QueryClient
    /** The session's modules (KAN-872); every module with prices by default, as the manager's. */
    readableModules?: Array<{ module: string; withPrices: boolean }>
    /** Under the kit's presentation boundary: the customer's hero (KAN-1265 PR 14b). */
    presenting?: boolean
  } = {},
) {
  const backend = installFakeBackend([
    ...(readableModules
      ? [
          {
            method: 'GET',
            match: /\/auth\/me$/,
            handler: () => ({
              user: { id: 'u-1', firstName: 'Fia', lastName: 'Finanz', email: 'fia@example.ch', accessRoles: ['finance'], isDealerManager: false },
              activeDealership: { id: 'dealership-1', legalName: 'Test Motors AG', status: 'active' },
              memberships: [{ id: 'dealership-1', legalName: 'Test Motors AG', status: 'active' }],
              entitlements: ['sales'],
              writableCapabilities: [],
              readableModules,
            }),
          } satisfies FakeRoute,
        ]
      : []),
    ...CODED_REFERENCE_ROUTES,
    { method: 'GET', match: new RegExp(`^/inventory/stock-items/${item.id}/media$`), handler: typeof media === 'function' ? media : () => media },
    { method: 'GET', match: new RegExp(`^/inventory/stock-items/${item.id}/publishing/autoscout24$`), handler: () => listing },
    { method: 'GET', match: /^\/configurations\/cfg-1$/, handler: configuration ?? (() => configurationRead({ fuelType: 'petrol', transmission: 'manual' })) },
    ...(specification ? [{ method: 'GET', match: /^\/catalogue\/variants\/v1\/specification$/, handler: specification } satisfies FakeRoute] : []),
  ])
  renderWithProviders(
    <>
      <div data-testid="header-badges">
        <CarBadges item={item} locale="de-CH" />
      </div>
      {presenting ? (
        <PresentationBoundary>
          <CarHero item={item} locale="de-CH" onChangePrice={onChangePrice} />
        </PresentationBoundary>
      ) : (
        <CarHero item={item} locale="de-CH" onChangePrice={onChangePrice} />
      )}
    </>,
    { queryClient },
  )
  return backend
}

/** The badges as the header's row shows them, in order. */
const badgeTexts = () => [...screen.getByTestId('car-badges').children].map((badge) => badge.textContent)

const fact = (id: string) => screen.getByTestId(`car-hero-fact-${id}`)

afterEach(() => cleanup())

describe('CarHero — the car page\'s top (KAN-1265)', () => {
  it('a bought used car: its first photo, badges, six facts and the price with «Preis ändern»', async () => {
    const user = userEvent.setup()
    const onChangePrice = vi.fn()
    renderHero(BOUGHT, { media: PHOTOS, onChangePrice })

    const photo = await screen.findByRole('img', { name: 'Škoda Kodiaq 2.0 TDI' })
    expect(photo).toHaveAttribute('src', 'https://cdn.example.ch/kodiaq-1.jpg')
    expect(screen.getByTestId('car-hero-photo')).toHaveTextContent('2 Fotos')
    // The name and S-number are the header's, never the card's again.
    expect(screen.getByTestId('car-hero')).not.toHaveTextContent('Škoda Kodiaq')
    expect(screen.getByTestId('car-hero')).not.toHaveTextContent('S-000296')

    expect(badgeTexts()).toEqual(['Occasion', 'Eingekauft', i18n.t('stockEnums.reservationState.none')])

    expect(fact('firstRegistration')).toHaveTextContent('Erstinverkehrsetzung15.03.2021')
    expect(fact('odometer')).toHaveTextContent("Kilometer74'800 km")
    await waitFor(() => expect(fact('fuel')).toHaveTextContent('TreibstoffBenzin'))
    expect(fact('transmission')).toHaveTextContent('GetriebeSchaltgetriebe')
    expect(fact('location')).toHaveTextContent('StandortZürich')
    expect(fact('daysInStock')).toHaveTextContent('Standtage49')

    const price = screen.getByTestId('car-hero-price')
    expect(price).toHaveTextContent('Verkaufspreis')
    expect(within(price).getByTestId('car-hero-price-amount')).toHaveTextContent("CHF 52'900.00")
    expect(price).toHaveTextContent('inkl. MWST')
    // The purchase price is no figure of the box. BOUGHT carries no cost basis, as a reader
    // «ohne Preise» receives it (PR 4): neither the cost basis nor the margin row.
    expect(price).not.toHaveTextContent("29'050.00")
    expect(within(price).queryByTestId('car-hero-cost-basis')).not.toBeInTheDocument()
    await user.click(within(price).getByRole('button', { name: 'Preis ändern' }))
    expect(onChangePrice).toHaveBeenCalledOnce()
  })

  it('an ordered new car: «Nicht eingekauft», «Neuwagen», «ab Werk», «Unterwegs», no price and no photos', async () => {
    renderHero(ORDERED, { onChangePrice: vi.fn() })

    expect(await screen.findByText('Noch keine Fotos')).toBeInTheDocument()
    expect(screen.queryByRole('img')).not.toBeInTheDocument()
    expect(badgeTexts()).toEqual(['Neuwagen', 'Nicht eingekauft', i18n.t('stockEnums.reservationState.none')])
    expect(fact('firstRegistration')).toHaveTextContent('ErstinverkehrsetzungNeuwagen')
    expect(fact('odometer')).toHaveTextContent('Kilometerab Werk')
    expect(fact('fuel')).toHaveTextContent('Treibstoff—')
    expect(fact('transmission')).toHaveTextContent('Getriebe—')
    expect(fact('location')).toHaveTextContent('StandortUnterwegs')
    expect(fact('daysInStock')).toHaveTextContent('Standtage—')

    const price = screen.getByTestId('car-hero-price')
    expect(within(price).getByTestId('car-hero-price-amount')).toHaveTextContent(/^—$/)
    expect(price).toHaveTextContent('noch kein Verkaufspreis')
    expect(price).not.toHaveTextContent('inkl. MWST')
    // Nothing to change yet: the price is set where it is edited today.
    expect(within(price).queryByRole('button')).not.toBeInTheDocument()
  })

  it('a used car without km or first registration says «—», not «ab Werk»', async () => {
    renderHero({ ...BOUGHT, odometerKm: null, firstRegistrationDate: null, configurationId: null })

    expect(await screen.findByTestId('car-hero-fact-odometer')).toHaveTextContent('Kilometer—')
    expect(fact('firstRegistration')).toHaveTextContent('Erstinverkehrsetzung—')
  })

  it('«Unterwegs» is the ordered car\'s alone: a used car or a trade-in not here yet says «—»', async () => {
    renderHero({ ...ORDERED, condition: 'used' })
    expect(await screen.findByTestId('car-hero-fact-location')).toHaveTextContent(/^Standort—$/)
    cleanup()

    // «Noch bei der Kundin, kommt am …» needs a handover date the read lacks (PR 8).
    renderHero({ ...ORDERED, condition: 'used', pipelineRef: 'contract:c-1:trade_in' })
    expect(await screen.findByTestId('car-hero-fact-location')).toHaveTextContent(/^Standort—$/)
  })

  it('claims «Noch keine Fotos» only once the photos were read: not while they load, not when the read fails', async () => {
    let answer: (value: unknown) => void = () => {}
    renderHero(ORDERED, { media: () => new Promise((resolve) => (answer = resolve)) })
    const photo = await screen.findByTestId('car-hero-photo')
    expect(photo).not.toHaveTextContent('Noch keine Fotos')
    answer([])
    await waitFor(() => expect(photo).toHaveTextContent('Noch keine Fotos'))
    cleanup()

    // The publishing routes answer 404 to a Betrieb without the sales module.
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    renderHero(ORDERED, { queryClient, media: () => status(404, { error: { code: 'not_found', message: 'Not found' } }) })
    const refused = await screen.findByTestId('car-hero-photo')
    await waitFor(() => expect(queryClient.getQueryState(['stock-item', ORDERED.id, 'media'])?.status).toBe('error'))
    expect(refused).not.toHaveTextContent('Noch keine Fotos')
    expect(within(refused).queryByRole('img')).not.toBeInTheDocument()
  })

  it('a trade-in is «Eintausch», before and after its purchase', async () => {
    renderHero({ ...ORDERED, condition: 'used', pipelineRef: 'contract:c-1:trade_in', tradeInVin: 'WVWZZZ1KZAW000001' })
    expect(await screen.findByText('Eintausch')).toBeInTheDocument()
    expect(screen.queryByText('Occasion')).not.toBeInTheDocument()
    cleanup()

    renderHero({ ...BOUGHT, pipelineRef: 'contract:c-1:trade_in' })
    await screen.findByTestId('car-badges')
    expect(badgeTexts().slice(0, 2)).toEqual(['Eintausch', 'Eingekauft'])
  })

  it('a published car: «Auf AutoScout24 seit …» after the purchase badge; an unpublished one has none', async () => {
    renderHero(BOUGHT, { listing: publishing('published', '2026-12-03T10:15:00Z') })

    expect(await screen.findByText('Auf AutoScout24 seit 03.12.2026')).toBeInTheDocument()
    expect(badgeTexts().slice(0, 3)).toEqual(['Occasion', 'Eingekauft', 'Auf AutoScout24 seit 03.12.2026'])
    cleanup()

    renderHero(BOUGHT, { listing: publishing('not_published', '2026-12-03T10:15:00Z') })
    await screen.findByTestId('car-badges')
    await waitFor(() => expect(screen.getByTestId('car-hero-fact-fuel')).toHaveTextContent('Benzin'))
    expect(screen.queryByText(/AutoScout24/)).not.toBeInTheDocument()
  })

  it('keeps today\'s plate, reservation and left-stock badges after the board\'s three', async () => {
    renderHero({ ...BOUGHT, plate: 'ZH 123456', reservationState: 'reserved' })
    await screen.findByTestId('car-badges')
    expect(badgeTexts()).toEqual([
      'Occasion',
      'Eingekauft',
      'ZH 123456',
      i18n.t('stockEnums.reservationState.reserved'),
    ])
    cleanup()

    renderHero({ ...BOUGHT, leftStockAt: '2026-12-18T12:00:00Z' })
    expect(await screen.findByText('Bestand verlassen am 18.12.2026')).toBeInTheDocument()
    expect(screen.queryByText(i18n.t('stockEnums.reservationState.none'))).not.toBeInTheDocument()
    cleanup()

    renderHero({ ...BOUGHT, lifecycleStatus: 'storno_pending' })
    await screen.findByTestId('car-badges')
    expect(badgeTexts().at(-1)).toBe(i18n.t('stockEnums.lifecycleStatus.storno_pending'))
  })

  it('speaks the UI language', async () => {
    await i18n.changeLanguage('fr')
    try {
      renderHero(ORDERED)
      expect(await screen.findByText('Pas encore de photos')).toBeInTheDocument()
      expect(screen.getByTestId('car-hero-price')).toHaveTextContent('pas encore de prix de vente')
      expect(fact('odometer')).toHaveTextContent("sortie d'usine")
    } finally {
      await i18n.changeLanguage('de')
    }
  })
})

// KAN-1265 PR 4, KAN-1327 (Anto, 24.12.2026): under the price, the server's cost basis and
// margin, both incl. VAT, «offen» while not known, «intern, nie auf einem Kundendokument» — and nothing of
// it for a reader without the figures.
describe('CarHero — the cost basis and the margin (KAN-1265 PR 4)', () => {
  const FIGURES: StockItemRead = { ...BOUGHT, costBasis: '27500.00', margin: '25400.00', marginPercent: '48.0' }
  const NOT_BOUGHT: StockItemRead = { ...ORDERED, costBasis: null, margin: null, marginPercent: null }
  const rows = async () => ({
    basis: await screen.findByTestId('car-hero-cost-basis'),
    margin: screen.getByTestId('car-hero-margin'),
  })
  const WITH_PRICES = (['stock', 'sales', 'valuations', 'contacts', 'vehicles'] as const).map((module) => ({ module, withPrices: true }))
  const without = (...modules: string[]) =>
    WITH_PRICES.map((read) => (modules.includes(read.module) ? { ...read, withPrices: false } : read))
  /** The session is read and the hero has drawn what it draws for it. */
  const sessionRead = async (backend: ReturnType<typeof installFakeBackend>) => {
    await waitFor(() => expect(backend.callsTo(/\/auth\/me$/)).toHaveLength(1))
    await screen.findByTestId('car-hero-price-amount')
    await new Promise((resolve) => setTimeout(resolve, 50))
  }

  it('a bought car with a sale price: the cost basis, the margin\'s amount, the footnote', async () => {
    renderHero(FIGURES)

    const { basis, margin } = await rows()
    expect(basis).toHaveTextContent("KostenbasisCHF 27'500.00")
    // The board's hero shows the amount alone; the percent is the price card's.
    expect(margin).toHaveTextContent(/^MargeCHF 25'400\.00$/)
    expect(screen.getByTestId('car-hero-price')).toHaveTextContent('intern, nie auf einem Kundendokument')
    expect(screen.getByTestId('car-hero-price')).toHaveTextContent("CHF 52'900.00")
  })

  it('a margin below zero reads with the minus sign', async () => {
    renderHero({ ...FIGURES, effectivePrice: '20000.00', costBasis: '21620.00', margin: '-1620.00', marginPercent: '-8.1' })

    expect((await rows()).margin).toHaveTextContent(/^Marge− CHF 1'620\.00$/)
  })

  it('«offen» while a figure is not known: a car not bought, a bought car without a sale price', async () => {
    renderHero(NOT_BOUGHT)
    expect((await rows()).basis).toHaveTextContent('Kostenbasisoffen')
    expect((await rows()).margin).toHaveTextContent('Margeoffen')
    expect(screen.getByTestId('car-hero-price')).toHaveTextContent('intern, nie auf einem Kundendokument')
    cleanup()

    renderHero({ ...FIGURES, effectivePrice: null, margin: null, marginPercent: null })
    expect((await rows()).basis).toHaveTextContent("KostenbasisCHF 27'500.00")
    expect((await rows()).margin).toHaveTextContent('Margeoffen')
  })

  it.each([
    ['Bestand', ['stock']],
    ['Verkauf', ['sales']],
  ])('a reader of %s «ohne Preise» alone still sees both rows (the looser setting decides, KAN-872)', async (_name, modules) => {
    renderHero(FIGURES, { readableModules: without(...modules) })
    const { basis, margin } = await rows()
    expect(basis).toHaveTextContent("KostenbasisCHF 27'500.00")
    expect(margin).toHaveTextContent(/^MargeCHF 25'400\.00$/)
  })

  it('a reader of Bestand and Verkauf «ohne Preise» sees neither row nor the footnote, on a car not bought or bought', async () => {
    // The bought car as the server sends it to such a reader (nulls), and with its figures: the
    // session decides whether rows are drawn, the server what they hold.
    for (const item of [NOT_BOUGHT, { ...FIGURES, costBasis: null, margin: null, marginPercent: null }, FIGURES]) {
      const backend = renderHero(item, { readableModules: without('stock', 'sales') })
      await sessionRead(backend)
      const price = screen.getByTestId('car-hero-price')
      expect(within(price).queryByTestId('car-hero-cost-basis')).not.toBeInTheDocument()
      expect(within(price).queryByTestId('car-hero-margin')).not.toBeInTheDocument()
      expect(price).not.toHaveTextContent('offen')
      expect(price).not.toHaveTextContent('intern, nie auf einem Kundendokument')
      cleanup()
    }
  })

  it('a session reading Bestand and Verkauf with prices — the manager\'s and staff\'s, as the server sends it — sees them', async () => {
    renderHero(NOT_BOUGHT, { readableModules: [{ module: 'stock', withPrices: true }, { module: 'sales', withPrices: true }] })
    expect((await rows()).basis).toHaveTextContent('Kostenbasisoffen')
  })

  it('a bought car whose cost basis arrives withheld draws no row, even when the session read prices', async () => {
    // The Betrieb's setting changed since the session was read: the server withholds, the page follows.
    const backend = renderHero({ ...FIGURES, purchasePrice: null, costBasis: null, margin: null, marginPercent: null })
    await sessionRead(backend)
    expect(screen.queryByTestId('car-hero-cost-basis')).not.toBeInTheDocument()
    expect(screen.getByTestId('car-hero-price')).not.toHaveTextContent('offen')
  })

  it('a VAT-charging supplier\'s car while the Betrieb has no VAT rate reads «offen» (KAN-1327)', async () => {
    renderHero({ ...FIGURES, purchasePrice: '27500.00', supplierIsVatRegistered: true, costBasis: null, margin: null, marginPercent: null })
    expect((await rows()).basis).toHaveTextContent('Kostenbasisoffen')
    expect((await rows()).margin).toHaveTextContent('Margeoffen')
  })

  it('speaks the UI language', async () => {
    await i18n.changeLanguage('fr')
    try {
      renderHero(FIGURES)
      expect((await rows()).basis).toHaveTextContent("Prix de revientCHF 27'500.00")
      expect((await rows()).margin).toHaveTextContent("MargeCHF 25'400.00")
      expect(screen.getByTestId('car-hero-price')).toHaveTextContent("interne, jamais sur un document remis à l'acheteur")
    } finally {
      await i18n.changeLanguage('de')
    }
  })
})

// ui-formats.md: a date-only value names a calendar day — pinned west of Greenwich.
describe('CarHero — the first registration keeps its day under Pacific/Honolulu', () => {
  let tz: string | undefined
  beforeAll(() => {
    tz = process.env.TZ
    process.env.TZ = 'Pacific/Honolulu'
  })
  afterAll(() => {
    if (tz === undefined) delete process.env.TZ
    else process.env.TZ = tz
  })

  it('renders 2021-03-01 as 01.03.2021, never the day before', async () => {
    renderHero({ ...BOUGHT, firstRegistrationDate: '2021-03-01', configurationId: null })

    expect(await screen.findByTestId('car-hero-fact-firstRegistration')).toHaveTextContent('Erstinverkehrsetzung01.03.2021')
    expect(screen.queryByText('28.02.2021')).not.toBeInTheDocument()
  })
})

// KAN-1265 PR 9b (Anto, 24.12.2026, rulings r, u): a new car, a demo car or a Tageszulassung with no
// photos of its own shows the catalogue's pictures, «n Katalogbilder», bought or not, until its first
// own photo; a used car never does.
describe('CarHero — the catalogue\'s pictures of a new car without photos', () => {
  const CATALOGUE = {
    images: [
      { imageKey: 'int-l', bildTyp: 'L', bildArt: 'I', imageUrl: 'https://img.example/id4-inside.jpg', sequence: 2 },
      { imageKey: 'ext-l', bildTyp: 'L', bildArt: 'A', imageUrl: 'https://img.example/id4-front.jpg', sequence: 1 },
      { imageKey: 'ext-s', bildTyp: 'S', bildArt: 'A', imageUrl: 'https://img.example/id4-thumb.jpg', sequence: 3 },
    ],
    imagesAvailable: true,
  }
  const NEW_ORDERED: StockItemRead = { ...ORDERED, configurationId: 'cfg-1' }
  const specReads = (backend: ReturnType<typeof renderHero>) =>
    backend.callsTo(/^\/catalogue\/variants\/v1\/specification$/, 'GET').length

  it('an ordered new car shows the first catalogue picture, «2 Katalogbilder» (schematics left out)', async () => {
    renderHero(NEW_ORDERED, { specification: () => CATALOGUE })
    const photo = await screen.findByTestId('car-hero-photo')
    await waitFor(() => expect(within(photo).getByRole('img')).toHaveAttribute('src', 'https://img.example/id4-front.jpg'))
    expect(photo).toHaveTextContent('2 Katalogbilder')
    expect(photo).not.toHaveTextContent('Noch keine Fotos')
    // Not a photo of this car: a screen reader hears it as the catalogue's.
    expect(within(photo).getByRole('img')).toHaveAccessibleName('Katalogbild: VW ID.4 Pro')
  })

  it('a bought new car without photos shows them too', async () => {
    renderHero({ ...BOUGHT, condition: 'new' }, { specification: () => CATALOGUE })
    expect(await screen.findByText('2 Katalogbilder')).toBeInTheDocument()
  })

  it('its own photos win, and the catalogue is not asked', async () => {
    const backend = renderHero({ ...BOUGHT, condition: 'new' }, { media: PHOTOS, specification: () => CATALOGUE })
    expect(await screen.findByText('2 Fotos')).toBeInTheDocument()
    expect(screen.queryByText(/Katalogbild/)).not.toBeInTheDocument()
    expect(specReads(backend)).toBe(0)
  })

  it('a used car never shows them: «Noch keine Fotos», the catalogue not asked', async () => {
    const backend = renderHero(BOUGHT, { specification: () => CATALOGUE })
    expect(await screen.findByText('Noch keine Fotos')).toBeInTheDocument()
    expect(specReads(backend)).toBe(0)
  })

  it.each(['demo', 'tagesz'] as const)('a %s car without photos shows them too', async (condition) => {
    renderHero({ ...BOUGHT, condition }, { specification: () => CATALOGUE })
    expect(await screen.findByText('2 Katalogbilder')).toBeInTheDocument()
  })

  it('claims nothing while the catalogue is asked; «Noch keine Fotos» once it has no pictures', async () => {
    let answer: (value: unknown) => void = () => {}
    const backend = renderHero(NEW_ORDERED, { specification: () => new Promise((resolve) => (answer = resolve)) })
    // The photos and the configuration have answered: the catalogue is being asked.
    await waitFor(() => expect(specReads(backend)).toBe(1))
    const photo = screen.getByTestId('car-hero-photo')
    expect(photo).not.toHaveTextContent('Noch keine Fotos')
    answer({ images: [], imagesAvailable: false })
    await waitFor(() => expect(photo).toHaveTextContent('Noch keine Fotos'))
    expect(within(photo).queryByRole('img')).not.toBeInTheDocument()
  })

  it('claims nothing while the configuration is still read', async () => {
    let answer: (value: unknown) => void = () => {}
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    const backend = renderHero(NEW_ORDERED, {
      configuration: () => new Promise((resolve) => (answer = resolve)),
      specification: () => ({ images: [], imagesAvailable: false }),
      queryClient,
    })
    // The photo read has answered (no photos) while the configuration read is still out.
    await waitFor(() => expect(queryClient.getQueryState(['stock-item', NEW_ORDERED.id, 'media'])?.status).toBe('success'))
    expect(backend.callsTo(/^\/configurations\/cfg-1$/, 'GET')).toHaveLength(1)
    const photo = screen.getByTestId('car-hero-photo')
    expect(photo).not.toHaveTextContent('Noch keine Fotos')
    answer(configurationRead({ catalogueVariantId: null }))
    await waitFor(() => expect(photo).toHaveTextContent('Noch keine Fotos'))
  })
})

// KAN-1604 (Anto, 2026-12-25, option A): a key fact the provider sent and Nexotec has not mapped.
describe('CarHero — a code Nexotec has not mapped (KAN-1604)', () => {
  it('says «Unbekannt (Code 11)» with its hint; a fact the provider did not send keeps its dash', async () => {
    const user = userEvent.setup()
    renderHero(BOUGHT, {
      configuration: () => configurationRead({ unmappedCodes: [{ field: 'fuelType', code: '11' }, { field: 'emissionStandard', code: null }] }),
    })

    await waitFor(() => expect(fact('fuel')).toHaveTextContent(/^TreibstoffUnbekannt \(Code 11\)$/))
    expect(fact('transmission')).toHaveTextContent(/^Getriebe—$/)
    expect(within(fact('transmission')).queryByRole('img')).not.toBeInTheDocument()

    await user.hover(within(fact('fuel')).getByRole('img', { name: i18n.t('common.fieldHintIcon') }))
    expect(await screen.findByRole('tooltip')).toHaveTextContent('Vom Anbieter geliefert, wird von Nexotec zugeordnet')
  })

  it('the gearbox too, and nothing of it once Nexotec has mapped the code', async () => {
    renderHero(BOUGHT, {
      configuration: () => configurationRead({ fuelType: 'petrol', unmappedCodes: [{ field: 'transmission', code: '77' }] }),
    })
    await waitFor(() => expect(fact('transmission')).toHaveTextContent(/^GetriebeUnbekannt \(Code 77\)$/))
    await waitFor(() => expect(fact('fuel')).toHaveTextContent(/^TreibstoffBenzin$/))
    expect(within(fact('fuel')).queryByRole('img')).not.toBeInTheDocument()
  })

  // The rule (vehicle-configurator.md, «except … under PresentMode»), as `ConfigurationSummaryCard` does: to the
  // customer an unmapped fact is not set — no «Unbekannt», no hint (KAN-1265 PR 14b, the customer's hero).
  it('says nothing of it to the customer: a dash, no hint', async () => {
    renderHero(BOUGHT, {
      presenting: true,
      configuration: () => configurationRead({ fuelType: null, unmappedCodes: [{ field: 'fuelType', code: '11' }, { field: 'transmission', code: '77' }] }),
    })
    await waitFor(() => expect(screen.getByTestId('present-price')).toBeInTheDocument())
    await waitFor(() => expect(fact('transmission')).toHaveTextContent(/^Getriebe/))
    for (const id of ['fuel', 'transmission']) {
      expect(fact(id)).not.toHaveTextContent('Unbekannt')
      expect(within(fact(id)).queryByRole('img')).not.toBeInTheDocument()
    }
  })
})
