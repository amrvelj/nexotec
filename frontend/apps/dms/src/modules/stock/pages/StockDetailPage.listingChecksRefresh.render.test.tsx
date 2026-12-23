// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { cleanup, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { ALL_ENTITLEMENTS, installFakeBackend, status, type FakeHandler, type FakeRoute } from '../../../test/fakeBackend'
import type { PublishingRead, StockItemRead } from '../../../api/types'
import { StockDetailPage } from './StockDetailPage'
import { MARGIN_PREVIEW_DEBOUNCE_MS } from '../components/stock-detail/CarPriceInPlace'

// KAN-1311: after «Verkaufspreis speichern» the chip under «Nicht publiziert»
// still read «✗ Verkaufspreis: Kein Effektivpreis hinterlegt.» while the open
// points' count went down: the listing checks are the server's read
// (`…/publishing/autoscout24`), and no write of the car but the storno read it
// again. Every write the detail answers with the car now does
// (`stockItemWritten`). The harness is the price card's (KAN-1265 PR 3).

const ID = 'st-1311'
const BOUGHT: StockItemRead = {
  id: ID, stockNumber: 'S-000303', vehicleLabel: 'Škoda Kodiaq 2.0 TDI', vin: 'TMBJJ7NS5L8012345', vehicleId: null,
  condition: 'used', conditionChangeTargets: [], lifecycleStatus: 'in_stock', reservationState: 'none', bodyStyle: null, exteriorColour: null,
  odometerKm: 74800, firstRegistrationDate: '2021-03-15', basePrice: null, listPrice: null, effectivePrice: '52900.00',
  notionalInputTaxApplicable: null, notionalInputTaxRate: null, notionalInputTaxAmount: null,
  notionalInputTaxOverridden: false, purchasePrice: '29050.00', purchaseDate: '2026-11-02', purchaseInvoiceRef: null,
  supplierContactId: null, supplierLabel: null, supplierIsVatRegistered: null, orderDate: null, expectedDelivery: null,
  inStockAt: '2026-11-02T10:00:00Z', leftStockAt: null, pipelineRef: null, locationId: null, locationLabel: null,
  valuationRefId: null, valuationRefSource: null, valuationRefAmount: null, valuationRefValuedAt: null,
  isInvoiceable: true, version: 3, createdAt: '2026-12-01T10:00:00Z', updatedAt: '2026-12-20T09:00:00Z',
}
/** Not bought, no sale price, a list price: an ordered new car in the pipeline. */
const ORDERED: StockItemRead = {
  ...BOUGHT, condition: 'new', lifecycleStatus: 'pipeline', vin: null, odometerKm: null, firstRegistrationDate: null,
  listPrice: '52900.00', effectivePrice: null, purchasePrice: null, purchaseDate: null, inStockAt: null,
}
const ALL_RIGHTS = ['stock_items', 'stock_acquisition', 'marketplace_publishing', 'sales_offers', 'sales_contracts']
const ITEM_PATH = new RegExp(`^/inventory/stock-items/${ID}$`)

interface Setup {
  item?: StockItemRead
  writable?: string[]
  /** The PATCH's answer; by default the item with the body applied and the next version. */
  patch?: FakeHandler
  /** PR 4: the margin preview's answer (`GET …/margin?price=`); none by default. */
  margin?: FakeHandler
  /** The session's modules (KAN-872); every one with prices by default. */
  readableModules?: Array<{ module: string; withPrices: boolean }>
}

const WITH_PRICES = (['stock', 'sales', 'valuations', 'contacts', 'vehicles'] as const).map((module) => ({ module, withPrices: true }))

const MARGIN_PATH = new RegExp(`^/inventory/stock-items/${ID}/margin$`)
const PUBLISHING_PATH = new RegExp(`^/inventory/stock-items/${ID}/publishing/autoscout24$`)

function install({ item = BOUGHT, writable = ALL_RIGHTS, patch, margin, readableModules = WITH_PRICES }: Setup = {}) {
  const page = { items: [], nextCursor: null, total: 0, totalIsEstimate: false }
  let current = item
  const routes: FakeRoute[] = [
    {
      method: 'GET',
      match: /\/auth\/me$/,
      handler: () => ({
        user: { id: 'u-1', firstName: 'Mia', lastName: 'Muster', email: 'mia@example.ch', accessRoles: ['sales'], isDealerManager: false },
        activeDealership: { id: 'dealership-1', legalName: 'Test Motors AG' },
        memberships: [{ id: 'dealership-1', legalName: 'Test Motors AG' }],
        entitlements: ALL_ENTITLEMENTS,
        writableCapabilities: writable,
        readableModules,
      }),
    },
    { method: 'GET', match: /\/me\/preferences\//, handler: () => ({ payload: {} }) },
    { method: 'GET', match: /\/reference-data/, handler: () => ({ items: [], nextCursor: null }) },
    { method: 'GET', match: ITEM_PATH, handler: () => current },
    {
      method: 'PATCH',
      match: ITEM_PATH,
      handler:
        patch ??
        ((req) => (current = { ...current, ...(req.body as Partial<StockItemRead>), version: current.version + 1 })),
    },
    ...(margin ? [{ method: 'GET', match: MARGIN_PATH, handler: margin } satisfies FakeRoute] : []),
    { method: 'GET', match: new RegExp(`^/inventory/stock-items/${ID}/ledger-entries$`), handler: () => ({ items: [] }) },
    { method: 'GET', match: new RegExp(`^/inventory/stock-items/${ID}/media$`), handler: () => [] },
    { method: 'GET', match: new RegExp(`^/inventory/stock-items/${ID}/equipment$`), handler: () => ({ ausstattungCodes: [], extras: [], eigenschaften: [] }) },
    {
      method: 'GET',
      match: new RegExp(`^/inventory/stock-items/${ID}/publishing/autoscout24$`),
      handler: () => {
        const priced = current.effectivePrice != null
        return {
          id: 'pub-1', stockItemId: ID, channel: 'autoscout24', state: 'not_published', transmissionStatus: 'transmitted', lastPublishedAt: null,
          lastAttemptedAt: null, lastTransmissionError: null,
          blockingConditions: priced ? [] : [{ field: 'Preis', message: 'Kein Effektivpreis hinterlegt.' }],
          listingChecks: [{ field: 'Preis', met: priced }],
          bemerkungen: null, haendlerbemerkungen: null,
          pdfDocumentRef: null, youtubeUrl: null, zusatztitel: null, zustandsbeschreibung: null, version: 1,
        } as PublishingRead
      },
    },
    { method: 'GET', match: new RegExp(`^/inventory/stock-items/${ID}/website-listing$`), handler: () => status(404, { error: { code: 'not_found', message: 'x' } }) },
    { method: 'GET', match: /^\/sales\/offers$/, handler: () => page },
    { method: 'GET', match: /^\/sales\/contracts$/, handler: () => page },
  ]
  return installFakeBackend(routes)
}

function renderPage() {
  renderWithProviders(
    <Routes>
      <Route path="/stock/:id" element={<StockDetailPage />} />
    </Routes>,
    { route: `/stock/${ID}` },
  )
}

const T = (key: string, options?: Record<string, unknown>) => i18n.t(key, options)
const openPoints = () => screen.findByRole('region', { name: /offene[rn]? Punkte?$/ })
const card = () => screen.findByRole('region', { name: T('stockDetail.hero.price.caption') })
const queryCard = () => screen.queryByRole('region', { name: T('stockDetail.hero.price.caption') })
const field = (region: HTMLElement) => within(region).getByRole('textbox', { name: T('stockDetail.priceInPlace.field') })
const saveButton = (region: HTMLElement) => within(region).getByRole('button', { name: T('stockDetail.priceInPlace.save') })

async function openFromOpenPoint(user: ReturnType<typeof userEvent.setup>) {
  await user.click(within(await openPoints()).getByRole('button', { name: T('stockDetail.openPoints.noPrice.step') }))
  return card()
}

async function openFromHero(user: ReturnType<typeof userEvent.setup>) {
  await user.click(within(await screen.findByTestId('car-hero')).getByRole('button', { name: T('stockDetail.hero.price.change') }))
  return card()
}

async function typeAmount(user: ReturnType<typeof userEvent.setup>, region: HTMLElement, value: string) {
  await user.clear(field(region))
  if (value) await user.type(field(region), value)
}

afterEach(() => {
  cleanup()
  window.localStorage.clear()
})

describe('StockDetailPage — a saved price reaches the listing checks (KAN-1311)', () => {
  it('reads the listing checks again after the price is saved, so the price chip turns met', async () => {
    const user = userEvent.setup()
    const backend = install({ item: ORDERED })
    renderPage()
    const conditions = async () =>
      within(await openPoints()).getByRole('list', { name: T('stockDetail.openPoints.notPublished.conditions') })

    // The chip's words: «✗ Verkaufspreis» while the check is not met, «✓ Verkaufspreis» once it is.
    expect(await conditions()).toHaveTextContent('✗ Verkaufspreis')
    const readsBefore = backend.callsTo(PUBLISHING_PATH, 'GET').length

    const region = await openFromOpenPoint(user)
    await typeAmount(user, region, '49900')
    await user.click(saveButton(region))

    await waitFor(() => expect(backend.callsTo(ITEM_PATH, 'PATCH')).toHaveLength(1))
    await waitFor(() => expect(backend.callsTo(PUBLISHING_PATH, 'GET').length).toBeGreaterThan(readsBefore))
    await waitFor(async () => expect(await conditions()).toHaveTextContent('✓ Verkaufspreis'))
  })
})
