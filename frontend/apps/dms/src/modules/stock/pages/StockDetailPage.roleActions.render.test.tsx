// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { cleanup, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { ALL_ENTITLEMENTS, ALL_READABLE_MODULES, installFakeBackend, type FakeRoute } from '../../../test/fakeBackend'
import type { StockItemRead } from '../../../api/types'
import { CODED_REFERENCE_ROUTES, configurationRead } from '../../vehicle/test/configuratorFixtures'
import { StockDetailPage } from './StockDetailPage'

// KAN-430 (Anto, 2026-10-30, option A) — since KAN-376 a salesperson creates
// stock items and lands on their detail, which offered the purchase booking,
// the cost booking and the publishing their role may not use, and ended in a
// 403. An action the role may never use is now hidden; the session read says
// which matrix rows the user may write (`writableCapabilities`).

const ID = 'st-role'
const ITEM: StockItemRead = {
  id: ID, stockNumber: 'S-000010', vehicleLabel: 'Škoda Octavia Combi', vin: null, vehicleId: null, condition: 'used', conditionChangeTargets: [],
  lifecycleStatus: 'pipeline', reservationState: 'none', bodyStyle: null, exteriorColour: null, odometerKm: null,
  firstRegistrationDate: null, basePrice: null, listPrice: null, effectivePrice: null,   notionalInputTaxApplicable: null, notionalInputTaxRate: null, notionalInputTaxAmount: null,
  notionalInputTaxOverridden: false, purchasePrice: null, purchaseDate: null, purchaseInvoiceRef: null,
  supplierContactId: null, supplierLabel: null, supplierIsVatRegistered: null, orderDate: null, expectedDelivery: null, inStockAt: null,
  leftStockAt: null, notForListingAt: null, notForListingBy: null, notForListingByLabel: null, pipelineRef: null, locationId: null, locationLabel: null, valuationRefId: null, valuationRefSource: null,
  valuationRefAmount: null, valuationRefValuedAt: null, isInvoiceable: false, version: 1,
  configurationId: null, configurationLabel: null,
  createdAt: '2026-10-30T00:00:00Z', updatedAt: '2026-10-30T00:00:00Z',
}

const publishing = (channel: string) => ({
  id: `pub-${channel}`, stockItemId: ID, channel, state: 'not_published', transmissionStatus: 'not_sent',
  lastPublishedAt: null, lastAttemptedAt: null, lastTransmissionError: null, zusatztitel: null, bemerkungen: null,
  zustandsbeschreibung: null, haendlerbemerkungen: null, youtubeUrl: null, pdfDocumentRef: null, version: 1,
  blockingConditions: [],
})

interface SessionFlags {
  /** The home Betrieb's flag on the user row — never what a screen is gated on. */
  isDealerManager?: boolean
  /** KAN-211: the active Betrieb's flag, the session's own. */
  isActiveDealershipManager?: boolean
  /** KAN-1265 PR 14: what the session reads, and «mit Preisen» or not; by default every module with prices. */
  readableModules?: { module: string; withPrices: boolean }[]
}

function session(writableCapabilities: string[], flags: SessionFlags = {}): FakeRoute {
  return {
    method: 'GET',
    match: /\/auth\/me$/,
    handler: () => ({
      user: { id: 'u-1', firstName: 'Sara', lastName: 'Verkauf', email: 'sara@example.ch', accessRoles: ['sales'], isDealerManager: flags.isDealerManager ?? false },
      activeDealership: { id: 'dealership-1', legalName: 'Test Motors AG' },
      memberships: [{ id: 'dealership-1', legalName: 'Test Motors AG' }],
      entitlements: ALL_ENTITLEMENTS,
      writableCapabilities,
      readableModules: flags.readableModules ?? ALL_READABLE_MODULES,
      isActiveDealershipManager: flags.isActiveDealershipManager ?? false,
    }),
  }
}

function install(
  writableCapabilities: string[],
  { zusatztitel = null, photos = [], flags = {}, item = ITEM }: { zusatztitel?: string | null; photos?: string[]; flags?: SessionFlags; item?: StockItemRead } = {},
) {
  return installFakeBackend([
    session(writableCapabilities, flags),
    ...CODED_REFERENCE_ROUTES,
    { method: 'GET', match: /\/reference-data\//, handler: () => ({ items: [], nextCursor: null }) },
    { method: 'GET', match: /^\/configurations\/cfg-1$/, handler: () => configurationRead() },
    { method: 'GET', match: new RegExp(`^/inventory/stock-items/${ID}$`), handler: () => item },
    { method: 'GET', match: new RegExp(`^/inventory/stock-items/${ID}/ledger-entries$`), handler: () => ({ items: [] }) },
    {
      method: 'GET',
      match: new RegExp(`^/inventory/stock-items/${ID}/publishing/(\\w+)$`),
      handler: (req) => ({ ...publishing(req.pathname.split('/').pop() as string), zusatztitel }),
    },
    {
      method: 'GET',
      match: new RegExp(`^/inventory/stock-items/${ID}/media$`),
      handler: () => photos.map((url, i) => ({ id: `m-${i}`, stockItemId: ID, url, position: i + 1 })),
    },
    {
      method: 'GET',
      match: new RegExp(`^/inventory/stock-items/${ID}/equipment$`),
      handler: () => ({ ausstattungCodes: [], extras: ['Anhängerkupplung'], eigenschaften: [], providerAusstattung: {} }),
    },
  ])
}

function render(tab?: string) {
  renderWithProviders(
    <Routes>
      <Route path="/stock/:id" element={<StockDetailPage />} />
    </Routes>,
    { route: tab ? `/stock/${ID}?tab=${tab}` : `/stock/${ID}` },
  )
}

const SALES = ['configurations', 'stock_items', 'stock_condition']
const INVENTORY = ['configurations', 'stock_items', 'stock_condition', 'stock_acquisition', 'marketplace_publishing']

afterEach(async () => {
  cleanup()
  await i18n.changeLanguage('de')
})

describe('StockDetailPage — what the role may never use is hidden (KAN-430)', () => {
  it('shows a salesperson no purchase booking, only that none is recorded', async () => {
    const user = userEvent.setup()
    install(SALES)
    render()

    await user.click(await screen.findByText(i18n.t('stockDetail.purchase.title')))

    expect(await screen.findByText(i18n.t('stockDetail.purchase.notRecorded'))).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: i18n.t('stockDetail.purchase.recordButton') })).not.toBeInTheDocument()
  })

  it('offers the purchase booking to a role that may book it', async () => {
    const user = userEvent.setup()
    install(INVENTORY)
    render()

    await user.click(await screen.findByText(i18n.t('stockDetail.purchase.title')))

    // The purchase card's and the open point «Nicht eingekauft»'s (KAN-1265).
    await waitFor(() => expect(screen.getAllByRole('button', { name: i18n.t('stockDetail.purchase.recordButton') })).toHaveLength(2))
  })

  it('shows a salesperson the Wagenbuch without the cost booking', async () => {
    install(SALES)
    render('wagenbuch')

    expect(await screen.findByText(i18n.t('stockDetail.wagenbuch.empty'))).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: i18n.t('stockDetail.wagenbuch.recordButton') })).not.toBeInTheDocument()
  })

  it('offers the cost booking to a role that may book it', async () => {
    install(INVENTORY)
    render('wagenbuch')

    expect(await screen.findByRole('button', { name: i18n.t('stockDetail.wagenbuch.recordButton') })).toBeInTheDocument()
  })

  it('shows a salesperson the channels, texts and photos read-only: no publishing, no editing', async () => {
    install(SALES, { zusatztitel: 'Top gepflegt', photos: ['https://cdn.example.ch/1.jpg'] })
    render('publishing')

    // One channel card: AutoScout24 is the one marketplace (KAN-949).
    expect((await screen.findAllByText(i18n.t('stockDetail.publishing.neverPublished'))).length).toBe(1)
    expect(
      screen.queryByRole('button', { name: i18n.t('stockDetail.publishing.publishTo', { channel: 'AutoScout24' }) }),
    ).not.toBeInTheDocument()
    // The texts and the photos are the role's to read (KAN-430 hides actions, never data).
    expect(await screen.findByText('Top gepflegt')).toBeInTheDocument()
    expect(screen.queryByRole('textbox')).not.toBeInTheDocument()
    expect(await screen.findByText(i18n.t('stockDetail.publishing.media.mainImage'))).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: i18n.t('stockDetail.publishing.media.addPhoto') })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: i18n.t('stockDetail.publishing.media.remove') })).not.toBeInTheDocument()
  })

  it('does not offer «Konfiguration zuordnen» to a role that may not write the stock item', async () => {
    install(['contacts'])
    render('technical')

    expect(await screen.findByText(i18n.t('stockDetail.configuration.missing'))).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: i18n.t('stockDetail.configuration.attach') })).not.toBeInTheDocument()
  })

  // KAN-511: the attach writes the configuration and the stock item, so either row alone is not enough.
  it.each([
    ['only the stock item', ['stock_items']],
    ['only the configuration', ['configurations']],
  ])('does not offer «Konfiguration zuordnen» to a role that may write %s', async (_, writableCapabilities) => {
    install(writableCapabilities)
    render('technical')

    expect(await screen.findByText(i18n.t('stockDetail.configuration.missing'))).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: i18n.t('stockDetail.configuration.attach') })).not.toBeInTheDocument()
  })

  it('offers «Konfiguration zuordnen» to a role that may write both', async () => {
    install(['stock_items', 'configurations'])
    render('technical')

    expect(await screen.findByRole('button', { name: i18n.t('stockDetail.configuration.attach') })).toBeInTheDocument()
  })

  it('offers publishing, listing texts and photos to a role that may publish', async () => {
    install(INVENTORY)
    render('publishing')

    expect(
      await screen.findByRole('button', { name: i18n.t('stockDetail.publishing.publishTo', { channel: 'AutoScout24' }) }),
    ).toBeInTheDocument()
    expect(screen.getByText(i18n.t('stockDetail.publishing.listingTextTitle'))).toBeInTheDocument()
    expect(screen.getByText(i18n.t('stockDetail.publishing.media.title'))).toBeInTheDocument()
  })
})

// KAN-211 (ADR-123): «Neu laden» of the car's catalogue details follows the
// session's own manager flag — the ACTIVE Betrieb's — never the home flag on
// the user row (platform-users.md). A home manager switched into a Betrieb they do
// not manage sees no button; a member who manages the active Betrieb does.
describe('StockDetailPage — «Neu laden» follows the active Betrieb\'s manager flag (KAN-211)', () => {
  const CONFIGURED = { ...ITEM, configurationId: 'cfg-1', configurationLabel: 'Volkswagen Golf GTI' } as StockItemRead

  it('offers it to a manager of the active Betrieb', async () => {
    install(SALES, { item: CONFIGURED, flags: { isDealerManager: false, isActiveDealershipManager: true } })
    render('technical')
    await screen.findByTestId('configuration-summary-card')
    expect(await screen.findByRole('button', { name: i18n.t('stockDetail.configuration.reloadDetails') })).toBeInTheDocument()
  })

  it('hides it from a home manager switched into a Betrieb they do not manage', async () => {
    install(SALES, { item: CONFIGURED, flags: { isDealerManager: true, isActiveDealershipManager: false } })
    render('technical')
    await screen.findByTestId('configuration-summary-card')
    expect(screen.queryByRole('button', { name: i18n.t('stockDetail.configuration.reloadDetails') })).not.toBeInTheDocument()
  })
})

// KAN-1265 PR 14 (Anto, 21.12.2026): «Wagenbuch», «Bewertungen» and the internal figures only for a role that
// reads cost and margin — Bestand or Verkauf «mit Preisen», the looser setting deciding (`MARGIN_FIGURE`).
describe('StockDetailPage — the tabs follow what the role reads (KAN-1265 PR 14)', () => {
  const tabNames = () => screen.getAllByRole('tab').map((tab) => tab.textContent)
  const reading = (withPrices: { stock: boolean; sales: boolean }) =>
    ALL_READABLE_MODULES.map((read) =>
      read.module === 'stock' || read.module === 'sales' ? { ...read, withPrices: withPrices[read.module] } : read,
    )

  it('shows a role reading Bestand and Verkauf «ohne Preise» no Wagenbuch and no Bewertungen, and reads no ledger', async () => {
    const backend = install(INVENTORY, { flags: { readableModules: reading({ stock: false, sales: false }) } })
    // A link to the Wagenbuch opens «Übersicht» instead, as a closed tab does (KAN-377).
    render('wagenbuch')

    await screen.findByRole('tab', { name: i18n.t('stockDetail.tabs.technical') })
    expect(tabNames()).toEqual([
      i18n.t('stockDetail.tabs.details'),
      i18n.t('stockDetail.tabs.publishing'),
      i18n.t('stockDetail.tabs.technical'),
      i18n.t('stockDetail.tabs.offersContracts'),
    ])
    expect(screen.getByRole('tab', { name: i18n.t('stockDetail.tabs.details') })).toHaveAttribute('aria-selected', 'true')
    expect(screen.queryByText(i18n.t('stockDetail.wagenbuch.empty'))).not.toBeInTheDocument()
    expect(backend.callsTo(/\/ledger-entries$/, 'GET')).toHaveLength(0)
    expect(backend.callsTo(/\/valuations$/, 'GET')).toHaveLength(0)
  })

  it('counts a tab where it has entries: two photos, no Wagenbuch booking', async () => {
    install(INVENTORY, { photos: ['https://cdn.example.ch/1.jpg', 'https://cdn.example.ch/2.jpg'] })
    render()

    await waitFor(() => expect(screen.getByRole('tab', { name: (n) => n.startsWith(i18n.t('stockDetail.tabs.publishing')) })).toHaveTextContent(/2$/))
    expect(screen.getByRole('tab', { name: (n) => n.startsWith(i18n.t('stockDetail.tabs.wagenbuch')) }).textContent).toBe(i18n.t('stockDetail.tabs.wagenbuch'))
  })

  it('«Technik & Ausstattung» holds the configuration and the equipment, «Übersicht» neither', async () => {
    install(INVENTORY)
    render()
    expect(await screen.findByText(i18n.t('stockDetail.commercial.title'))).toBeInTheDocument()
    expect(screen.queryByText(i18n.t('stockDetail.configuration.missing'))).not.toBeInTheDocument()
    expect(screen.queryByText('Anhängerkupplung')).not.toBeInTheDocument()

    await userEvent.setup().click(screen.getByRole('tab', { name: i18n.t('stockDetail.tabs.technical') }))
    expect(await screen.findByText(i18n.t('stockDetail.configuration.missing'))).toBeInTheDocument()
    expect(await screen.findByText('Anhängerkupplung')).toBeInTheDocument()
    expect(screen.queryByText(i18n.t('stockDetail.commercial.title'))).not.toBeInTheDocument()
  })

  it('shows them to a role reading one of the two «mit Preisen»', async () => {
    install(SALES, { flags: { readableModules: reading({ stock: false, sales: true }) } })
    render('wagenbuch')

    expect(await screen.findByText(i18n.t('stockDetail.wagenbuch.empty'))).toBeInTheDocument()
    expect(tabNames()).toEqual([
      i18n.t('stockDetail.tabs.details'),
      i18n.t('stockDetail.tabs.publishing'),
      i18n.t('stockDetail.tabs.technical'),
      i18n.t('stockDetail.tabs.wagenbuch'),
      i18n.t('stockDetail.tabs.evaluation'),
      i18n.t('stockDetail.tabs.offersContracts'),
    ])
  })
})
