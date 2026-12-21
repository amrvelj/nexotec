// @vitest-environment jsdom
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from 'vitest'
import { cleanup, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../../i18n'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { QueryClient } from '@tanstack/react-query'
import { installFakeBackend, status } from '../../../../test/fakeBackend'
import { CODED_REFERENCE_ROUTES, configurationRead } from '../../../vehicle/test/configuratorFixtures'
import type { MediaRead, PublishingRead, StockItemRead } from '../../../../api/types'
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
  inStockAt: '2026-11-02T10:00:00Z', leftStockAt: null, pipelineRef: null, locationId: 'loc-1', locationLabel: 'Zürich',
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
  { media = [], listing = publishing('not_published', null), onChangePrice, queryClient }: { media?: MediaAnswer; listing?: PublishingRead; onChangePrice?: () => void; queryClient?: QueryClient } = {},
) {
  installFakeBackend([
    ...CODED_REFERENCE_ROUTES,
    { method: 'GET', match: new RegExp(`^/inventory/stock-items/${item.id}/media$`), handler: typeof media === 'function' ? media : () => media },
    { method: 'GET', match: new RegExp(`^/inventory/stock-items/${item.id}/publishing/autoscout24$`), handler: () => listing },
    { method: 'GET', match: /^\/configurations\/cfg-1$/, handler: () => configurationRead({ fuelType: 'petrol', transmission: 'manual' }) },
  ])
  renderWithProviders(
    <>
      <div data-testid="header-badges">
        <CarBadges item={item} locale="de-CH" />
      </div>
      <CarHero item={item} locale="de-CH" onChangePrice={onChangePrice} />
    </>,
    { queryClient },
  )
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
    // Cost basis and margin wait for the server's fields (a later pull request).
    expect(price).not.toHaveTextContent("29'050.00")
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
