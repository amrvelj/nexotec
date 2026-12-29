// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { act, cleanup, fireEvent, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient } from '@tanstack/react-query'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { ALL_ENTITLEMENTS, ALL_READABLE_MODULES, installFakeBackend, status, type FakeHandler, type FakeRoute } from '../../../test/fakeBackend'
import type { BlockingCondition, MediaRead, PublishingRead, StockItemRead } from '../../../api/types'
import { StockDetailPage } from './StockDetailPage'
import { StockDetailContent } from '../components/stock-detail/StockDetailContent'

// KAN-1265 PR 2 (ADR-380 (8); Anto's ruling of 21.12.2026): the open points
// under the car page's top — each shown only when it holds, in a fixed order,
// each with its step for a role that may take it; the box folds, open by
// default, the choice kept as the user's preference; none left: the green line.

const ID = 'st-op'
const BOUGHT: StockItemRead = {
  id: ID, stockNumber: 'S-000296', vehicleLabel: 'Škoda Kodiaq 2.0 TDI', vin: 'TMBJJ7NS5L8012345', vehicleId: null,
  condition: 'used', conditionChangeTargets: [], lifecycleStatus: 'in_stock', reservationState: 'none', bodyStyle: null, exteriorColour: null,
  odometerKm: 74800, firstRegistrationDate: '2021-03-15', basePrice: null, listPrice: null, effectivePrice: '52900.00',
  notionalInputTaxApplicable: null, notionalInputTaxRate: null, notionalInputTaxAmount: null,
  notionalInputTaxOverridden: false, purchasePrice: '29050.00', purchaseDate: '2026-11-02', purchaseInvoiceRef: null,
  supplierContactId: null, supplierLabel: null, supplierIsVatRegistered: null, orderDate: null, expectedDelivery: null,
  inStockAt: '2026-11-02T10:00:00Z', leftStockAt: null, notForListingAt: null, notForListingBy: null, notForListingByLabel: null, pipelineRef: null, locationId: null, locationLabel: null,
  valuationRefId: null, valuationRefSource: null, valuationRefAmount: null, valuationRefValuedAt: null,
  isInvoiceable: true, version: 3, createdAt: '2026-12-01T10:00:00Z', updatedAt: '2026-12-20T09:00:00Z',
}
/** Not bought, no price: an ordered new car in the pipeline. */
const ORDERED: StockItemRead = {
  ...BOUGHT, condition: 'new', lifecycleStatus: 'pipeline', vin: null, odometerKm: null, firstRegistrationDate: null,
  effectivePrice: null, purchasePrice: null, purchaseDate: null, inStockAt: null,
}
const PHOTO: MediaRead[] = [{ id: 'm-1', url: 'https://cdn.example.ch/kodiaq.jpg', position: 1 }]
const PHOTOS_MISSING: BlockingCondition = { field: 'Bilder', message: 'Keine eigenen Fotografien vorhanden.' }
const COLOUR_MISSING: BlockingCondition = { field: 'Aussenfarbe', message: 'Keine Farbe hinterlegt.' }
const ALL_RIGHTS = ['stock_items', 'stock_acquisition', 'marketplace_publishing', 'sales_offers', 'sales_contracts']
const PREFERENCE = /\/me\/preferences\/detail:stock\.openPoints$/

/** A read as the server sends it: its checks' unmet ones are exactly its blocking list (PR 5). */
function listing(state: PublishingRead['state'], blockingConditions: BlockingCondition[] = []): PublishingRead {
  return {
    id: 'pub-1', stockItemId: ID, channel: 'autoscout24', state, transmissionStatus: 'transmitted', lastPublishedAt: null,
    lastAttemptedAt: null, lastTransmissionError: null, blockingConditions,
    listingChecks: blockingConditions.map((c) => ({ field: c.field, met: false, code: c.code })), bemerkungen: null, haendlerbemerkungen: null,
    pdfDocumentRef: null, youtubeUrl: null, zusatztitel: null, zustandsbeschreibung: null, version: 1,
  } as PublishingRead
}

interface Setup {
  item?: StockItemRead
  media?: MediaRead[] | FakeHandler
  publishing?: PublishingRead | FakeHandler
  writable?: string[]
  storedFold?: { schemaVersion: 1; open: boolean }
  /** Routes answered before the page's own. */
  extra?: FakeRoute[]
}

function install({ item = BOUGHT, media = [], publishing = listing('not_published', [PHOTOS_MISSING]), writable = ALL_RIGHTS, storedFold, extra = [] }: Setup = {}) {
  const page = { items: [], nextCursor: null, total: 0, totalIsEstimate: false }
  let current = publishing
  // KAN-1265 PR 6: «Nicht inserieren» marks the car (the server's answer is the car).
  let car = item
  const routes: FakeRoute[] = [
    ...extra,
    {
      method: 'GET',
      match: /\/auth\/me$/,
      handler: () => ({
        user: { id: 'u-1', firstName: 'Mia', lastName: 'Muster', email: 'mia@example.ch', accessRoles: ['sales'], isDealerManager: false },
        activeDealership: { id: 'dealership-1', legalName: 'Test Motors AG' },
        memberships: [{ id: 'dealership-1', legalName: 'Test Motors AG' }],
        entitlements: ALL_ENTITLEMENTS,
        readableModules: ALL_READABLE_MODULES,
        writableCapabilities: writable,
      }),
    },
    { method: 'GET', match: PREFERENCE, handler: () => ({ payload: storedFold ?? {} }) },
    { method: 'GET', match: /\/reference-data/, handler: () => ({ items: [], nextCursor: null }) },
    { method: 'GET', match: new RegExp(`^/inventory/stock-items/${ID}$`), handler: () => car },
    {
      method: 'POST',
      match: new RegExp(`^/inventory/stock-items/${ID}/not-for-listing$`),
      handler: () => (car = { ...car, notForListingAt: new Date().toISOString(), notForListingBy: 'u-1', notForListingByLabel: 'Peter Keller', version: car.version + 1 }),
    },
    {
      method: 'DELETE',
      match: new RegExp(`^/inventory/stock-items/${ID}/not-for-listing$`),
      handler: () => (car = { ...car, notForListingAt: null, notForListingBy: null, notForListingByLabel: null, version: car.version + 1 }),
    },
    { method: 'GET', match: new RegExp(`^/inventory/stock-items/${ID}/ledger-entries$`), handler: () => ({ items: [] }) },
    { method: 'GET', match: new RegExp(`^/inventory/stock-items/${ID}/media$`), handler: typeof media === 'function' ? media : () => media },
    { method: 'GET', match: new RegExp(`^/inventory/stock-items/${ID}/equipment$`), handler: () => ({ ausstattungCodes: [], extras: [], eigenschaften: [] }) },
    {
      method: 'GET',
      match: new RegExp(`^/inventory/stock-items/${ID}/publishing/autoscout24$`),
      handler: (req) => (typeof current === 'function' ? current(req) : current),
    },
    {
      method: 'POST',
      match: new RegExp(`^/inventory/stock-items/${ID}/publishing/autoscout24/publish$`),
      handler: () => (current = listing('published')),
    },
    { method: 'GET', match: new RegExp(`^/inventory/stock-items/${ID}/website-listing$`), handler: () => status(404, { error: { code: 'not_found', message: 'x' } }) },
    { method: 'GET', match: /^\/sales\/offers$/, handler: () => page },
    { method: 'GET', match: /^\/sales\/contracts$/, handler: () => page },
  ]
  return installFakeBackend(routes)
}

function renderPage(route = `/stock/${ID}`) {
  renderWithProviders(
    <Routes>
      <Route path="/stock/:id" element={<StockDetailPage />} />
    </Routes>,
    { route },
  )
}

const box = () => screen.findByRole('region', { name: /offene[rn]? Punkte?$/ })
/** The green line is a status; so is the page's skeleton before the car is read (KAN-946). */
const greenLine = () => waitFor(() => {
  const line = screen.getByRole('status')
  expect(line).not.toHaveTextContent(i18n.t('common.loading'))
  return line
})
const rowsOf = (region: HTMLElement) => [...region.querySelectorAll('[data-open-point]')].map((row) => row.getAttribute('data-open-point'))
const row = (region: HTMLElement, id: string) => region.querySelector(`[data-open-point="${id}"]`) as HTMLElement

afterEach(() => {
  cleanup()
  window.localStorage.clear()
})

describe('StockDetailPage — the open points (KAN-1265 PR 2)', () => {
  it('a body AutoScout24 has no word for: the chip «Karosserie» says why, by its code (KAN-1665)', async () => {
    const notWorded = { field: 'Aufbau', message: 'Für diese Karosserieform kennt der Marktplatz keine Bezeichnung.', code: 'body_style_not_worded' }
    install({ item: ORDERED, publishing: listing('not_published', [notWorded]) })
    renderPage()

    const region = await box()
    const [chip] = within(row(region, 'notPublished')).getAllByRole('listitem').filter((c) => c.textContent?.includes('Karosserie'))
    expect(chip).toHaveAttribute('title', i18n.t('stockDetail.publishing.blockingConditionByCode.body_style_not_worded'))
  })

  it('an ordered car: all four, in order, «Einkauf erfassen» filled and the other steps outline, above the tabs', async () => {
    install({ item: ORDERED, publishing: listing('not_published', [PHOTOS_MISSING, COLOUR_MISSING]) })
    renderPage()

    const region = await box()
    expect(region).toHaveAccessibleName('4 offene Punkte')
    expect(rowsOf(region)).toEqual(['notBought', 'noPrice', 'noPhotos', 'notPublished'])
    // An ordered car's «Bestellt bei … am …» needs data no writer fills yet (PR 8): no explanation.
    expect(row(region, 'notBought')).toHaveTextContent(/^Nicht eingekauftEinkauf erfassen$/)
    expect(row(region, 'noPrice')).toHaveTextContent('Kein VerkaufspreisOhne Preis keine Offerte und kein Inserat.')
    expect(row(region, 'noPhotos')).toHaveTextContent('Keine FotosOhne Fotos gibt es kein Inserat. Das erste Foto wird das Titelbild.')
    // The board's words, translated; the Publikation tab's sentence on hover.
    const chips = within(row(region, 'notPublished')).getAllByRole('listitem')
    // A new car also says it needs no first registration, as the board does.
    expect(chips.map((chip) => chip.textContent)).toEqual(['✗ Fotos', '✗ Aussenfarbe', '✓ Neuwagen, keine Erstinverkehrsetzung nötig'])
    expect(chips[0]).toHaveAttribute('title', i18n.t('stockDetail.publishing.blockingCondition.Bilder'))
    // KAN-1264 (ADR-380 (6)): an unbought car may be listed, and its row says so.
    expect(row(region, 'notPublished')).toHaveTextContent('Inserieren geht auch vor dem Einkauf, zum Beispiel für einen bestellten Wagen.')

    const variants = within(region).getAllByRole('button').filter((b) => b.hasAttribute('data-variant'))
    expect(variants.map((b) => [b.textContent, b.getAttribute('data-variant')])).toEqual([
      ['Einkauf erfassen', 'filled'],
      ['Verkaufspreis setzen', 'outline'],
      ['Fotos hinzufügen', 'outline'],
      ['Auf AutoScout24 publizieren', 'outline'],
    ])
    expect(region.compareDocumentPosition(screen.getByRole('tablist')) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    // The header's own primary stays (ADR-061).
    expect(screen.getByRole('button', { name: i18n.t('stockDetail.actions.createContract') })).toHaveAttribute('data-variant', 'filled')
  })

  it('a bought car with a price and photos shows only «Nicht publiziert», titled «Ein offener Punkt», its step filled', async () => {
    install({ media: PHOTO, publishing: listing('not_published') })
    renderPage()

    const region = await box()
    expect(region).toHaveAccessibleName('Ein offener Punkt')
    expect(rowsOf(region)).toEqual(['notPublished'])
    // A bought car needs no word about listing before the purchase (KAN-1264).
    expect(region).not.toHaveTextContent('vor dem Einkauf')
    expect(within(region).getByRole('button', { name: 'Auf AutoScout24 publizieren' })).toHaveAttribute('data-variant', 'filled')
  })

  it('explains «Nicht eingekauft» only from what the read carries: a used car taken in by its date, a trade-in not at all', async () => {
    install({ item: { ...ORDERED, condition: 'used' } })
    renderPage()
    expect(row(await box(), 'notBought')).toHaveTextContent('Aufgenommen am 01.12.2026. Der Einkauf ist noch nicht erfasst.')
    cleanup()

    install({ item: { ...ORDERED, condition: 'used', pipelineRef: 'contract:c-1:trade_in' } })
    renderPage()
    expect(row(await box(), 'notBought')).toHaveTextContent(/^Nicht eingekauftEinkauf erfassen$/)
  })

  it('opens by default and folds to one line naming the points; the choice is the user\'s preference', async () => {
    const user = userEvent.setup()
    const backend = install({ item: ORDERED, publishing: listing('not_published') })
    renderPage()

    const region = await box()
    const toggle = within(region).getByRole('button', { name: 'Zuklappen' })
    expect(toggle).toHaveAttribute('aria-expanded', 'true')
    await user.click(toggle)

    expect(within(region).getByRole('button', { name: 'Aufklappen' })).toHaveAttribute('aria-expanded', 'false')
    expect(region).toHaveTextContent('Nicht eingekauft · Kein Verkaufspreis · Keine Fotos · Nicht publiziert')
    expect(within(region).queryByRole('button', { name: 'Einkauf erfassen' })).not.toBeInTheDocument()
    await waitFor(() => expect(backend.callsTo(PREFERENCE, 'PUT').at(-1)?.body).toEqual({ schemaVersion: 1, open: false }), { timeout: 2000 })
  })

  it('a car opened with the stored choice «folded» shows the folded box', async () => {
    install({ item: ORDERED, storedFold: { schemaVersion: 1, open: false } })
    renderPage()

    const region = await box()
    expect(await within(region).findByRole('button', { name: 'Aufklappen' })).toHaveAttribute('aria-expanded', 'false')
    expect(within(region).queryByRole('button', { name: 'Verkaufspreis setzen' })).not.toBeInTheDocument()
  })

  it('the chips and the early press speak the user\'s language; a field the screen does not know keeps its name', async () => {
    const user = userEvent.setup()
    await i18n.loadLanguages('fr')
    await i18n.changeLanguage('fr')
    try {
      install({ media: PHOTO, publishing: listing('not_published', [PHOTOS_MISSING, { field: 'Aufbau', message: 'x' }, { field: 'Neu', message: 'x' }]) })
      renderPage()
      const region = await screen.findByRole('region', { name: i18n.t('stockDetail.openPoints.title', { count: 1 }) })
      expect(within(region).getAllByRole('listitem').map((chip) => chip.textContent)).toEqual(['✗ Photos', '✗ Carrosserie', '✗ Neu'])
      await user.click(within(region).getByRole('button', { name: i18n.t('stockDetail.publishing.publishTo', { channel: 'AutoScout24' }) }))
      expect(within(region).getByRole('alert')).toHaveTextContent('Pas encore possible, il manque : Photos, Carrosserie, Neu.')
    } finally {
      await i18n.changeLanguage('de')
    }
  })

  it('the listing\'s checks: ✓ met in green, ✗ missing in red, in the board\'s order whatever the server\'s (KAN-1265 PR 5)', async () => {
    const checks: PublishingRead['listingChecks'] = [
      { field: 'Bilder', met: false }, { field: 'Preis', met: true }, { field: 'Aussenfarbe', met: true },
      { field: 'Aufbau', met: true }, { field: 'Kilometer', met: true }, { field: 'InvSetzJahr', met: false },
    ]
    install({ publishing: { ...listing('not_published', [PHOTOS_MISSING, { field: 'InvSetzJahr', message: 'x' }]), listingChecks: checks } })
    renderPage()

    const chips = within(row(await box(), 'notPublished')).getAllByRole('listitem')
    expect(chips.map((chip) => chip.textContent)).toEqual([
      '✓ Verkaufspreis', '✗ Fotos', '✓ Aussenfarbe', '✓ Karosserie', '✓ Kilometerstand', '✗ Erstinverkehrsetzung',
    ])
    // The kit's tones (tokens only): success for a met check, destructive for a missing one.
    const colour = (chip: HTMLElement) => (chip.firstElementChild as HTMLElement).style.color
    expect(colour(chips[0])).toBe(colour(chips[2]))
    expect(colour(chips[1])).not.toBe(colour(chips[0]))
    expect(chips[1]).toHaveAttribute('title', i18n.t('stockDetail.publishing.blockingCondition.Bilder'))
    expect(chips[0]).not.toHaveAttribute('title')
  })

  it('a new car says where the first registration would stand that it needs none, as the board does', async () => {
    const checks: PublishingRead['listingChecks'] = [
      { field: 'Bilder', met: false }, { field: 'Preis', met: false },
      { field: 'Aussenfarbe', met: true }, { field: 'Aufbau', met: true }, { field: 'Kilometer', met: true }, { field: 'Marke', met: true },
    ]
    const unmet = checks!.filter((c) => !c.met).map((c) => ({ field: c.field, message: 'x' }))
    install({ item: ORDERED, publishing: { ...listing('not_published', unmet), listingChecks: checks } })
    renderPage()

    const chips = within(row(await box(), 'notPublished')).getAllByRole('listitem')
    expect(chips.map((chip) => chip.textContent)).toEqual([
      '✗ Verkaufspreis', '✗ Fotos', '✓ Aussenfarbe', '✓ Karosserie', '✓ Kilometerstand',
      '✓ Neuwagen, keine Erstinverkehrsetzung nötig', '✓ Marke',
    ])
  })

  it('«Nicht inserieren» marks the car with its version: the point goes, the line says who and «heute», the header says it (KAN-1265 PR 6)', async () => {
    const user = userEvent.setup()
    const backend = install({ item: { ...BOUGHT, effectivePrice: null } })
    renderPage()

    const region = await box()
    expect(region).toHaveAccessibleName('3 offene Punkte')
    await user.click(within(row(region, 'notPublished')).getByRole('button', { name: 'Nicht inserieren' }))

    await waitFor(() => expect(backend.callsTo(/\/not-for-listing$/, 'POST')).toHaveLength(1))
    const sent = backend.callsTo(/\/not-for-listing$/, 'POST')[0]
    expect(sent.headers.get('If-Match')).toBe('3')
    expect(sent.headers.get('Idempotency-Key')).toBeTruthy()
    const line = await greenLine()
    expect(line).toHaveTextContent('Wird nicht inseriert (Peter Keller, heute).')
    expect(within(line).getByRole('button', { name: 'Rückgängig' })).toBeInTheDocument()
    // The board: `wPub: !published && !skipped` — two points left, «Nicht publiziert» gone.
    expect(rowsOf(await box())).toEqual(['noPrice', 'noPhotos'])
    expect(await box()).toHaveAccessibleName('2 offene Punkte')
    expect(within(screen.getByTestId('car-badges')).getByText('Wird nicht inseriert')).toBeInTheDocument()
    // The board's order: the box, then the line.
    expect((await box()).compareDocumentPosition(line) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  })

  it('«Rückgängig» sends the delete with the version and brings the point back', async () => {
    const user = userEvent.setup()
    const backend = install({
      media: PHOTO,
      item: { ...BOUGHT, notForListingAt: new Date().toISOString(), notForListingBy: 'u-1', notForListingByLabel: 'Peter Keller' },
    })
    renderPage()

    const line = await screen.findByText('Wird nicht inseriert (Peter Keller, heute).')
    await user.click(within(line.closest('[data-not-for-listing]') as HTMLElement).getByRole('button', { name: 'Rückgängig' }))

    await waitFor(() => expect(backend.callsTo(/\/not-for-listing$/, 'DELETE')).toHaveLength(1))
    expect(backend.callsTo(/\/not-for-listing$/, 'DELETE')[0].headers.get('If-Match')).toBe('3')
    expect(rowsOf(await box())).toEqual(['notPublished'])
    expect(screen.queryByText(/Wird nicht inseriert/)).not.toBeInTheDocument()
  })

  it('a double press of «Rückgängig» sends one delete, not a second one that would be stale', async () => {
    const backend = install({
      media: PHOTO,
      item: { ...BOUGHT, notForListingAt: new Date().toISOString(), notForListingBy: 'u-1', notForListingByLabel: 'Peter Keller' },
    })
    renderPage()

    const line = await screen.findByText('Wird nicht inseriert (Peter Keller, heute).')
    const undo = within(line.closest('[data-not-for-listing]') as HTMLElement).getByRole('button', { name: 'Rückgängig' })
    // Both presses before React renders again: a guard on state alone lets the second through.
    act(() => {
      undo.click()
      undo.click()
    })

    await waitFor(() => expect(screen.queryByText(/Wird nicht inseriert/)).not.toBeInTheDocument())
    expect(backend.callsTo(/\/not-for-listing$/, 'DELETE')).toHaveLength(1)
  })

  it('chosen on an earlier day it says the date; nothing else open: the line, then the green «Keine offenen Punkte»', async () => {
    install({
      media: PHOTO,
      item: { ...BOUGHT, notForListingAt: '2026-12-01T10:00:00Z', notForListingBy: 'u-1', notForListingByLabel: 'Peter Keller' },
    })
    renderPage()

    const line = await screen.findByText('Wird nicht inseriert (Peter Keller, 01.12.2026).')
    const done = await screen.findByText('Keine offenen Punkte. Das Fahrzeug ist bereit für den Verkauf.')
    expect(line.compareDocumentPosition(done) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    expect(screen.queryByRole('region', { name: /offene/ })).not.toBeInTheDocument()
    expect(screen.getAllByRole('status')).toHaveLength(2)
  })

  it('a role that may not publish sees neither «Nicht inserieren» nor «Rückgängig», the line stays', async () => {
    install({ writable: ['stock_items'] })
    renderPage()
    expect(within(row(await box(), 'notPublished')).queryByRole('button', { name: 'Nicht inserieren' })).not.toBeInTheDocument()
    cleanup()

    install({ media: PHOTO, writable: ['stock_items'], item: { ...BOUGHT, notForListingAt: '2026-12-01T10:00:00Z', notForListingByLabel: 'Peter Keller' } })
    renderPage()
    const line = (await screen.findByText(/Wird nicht inseriert \(Peter Keller/)).closest('[data-not-for-listing]') as HTMLElement
    expect(within(line).queryByRole('button')).not.toBeInTheDocument()
  })

  it('a refused mark says why in the UI language; a stale version offers «Neu laden», which reads the car again', async () => {
    const user = userEvent.setup()
    const backend = install({
      extra: [
        {
          method: 'POST',
          match: new RegExp(`^/inventory/stock-items/${ID}/not-for-listing$`),
          handler: () => status(409, { error: { code: 'conflict', message: 'x', details: { reason: 'not_for_listing_while_listed', channels: ['website'] } } }),
        },
      ],
    })
    renderPage()

    await user.click(within(row(await box(), 'notPublished')).getByRole('button', { name: 'Nicht inserieren' }))
    expect(await within(row(await box(), 'notPublished')).findByRole('alert')).toHaveTextContent(
      'Das Fahrzeug ist noch inseriert (Eigene Website). «Nicht inserieren» geht, wenn das Inserat zurückgezogen ist und nicht mehr erscheint.',
    )
    expect(backend.callsTo(/\/not-for-listing$/, 'POST')).toHaveLength(1)
    cleanup()

    const stale = install({
      extra: [
        {
          method: 'POST',
          match: new RegExp(`^/inventory/stock-items/${ID}/not-for-listing$`),
          handler: () => status(409, { error: { code: 'conflict', message: 'x', details: { currentVersion: 4, ifMatchVersion: 3 } } }),
        },
      ],
    })
    renderPage()
    await user.click(within(row(await box(), 'notPublished')).getByRole('button', { name: 'Nicht inserieren' }))
    const alert = await within(row(await box(), 'notPublished')).findByRole('alert')
    const reads = stale.callsTo(new RegExp(`^/inventory/stock-items/${ID}$`), 'GET').length
    await user.click(within(alert).getByRole('button', { name: i18n.t('common.inlineEdit.reload') }))
    await waitFor(() => expect(stale.callsTo(new RegExp(`^/inventory/stock-items/${ID}$`), 'GET').length).toBeGreaterThan(reads))
    expect(stale.callsTo(/\/not-for-listing$/, 'POST')).toHaveLength(1)
  })

  // The server clears the mark in the publish's own transaction; the page learns it only by reading the car again.
  const MARKED: StockItemRead = { ...BOUGHT, notForListingAt: '2026-12-01T10:00:00Z', notForListingBy: 'u-1', notForListingByLabel: 'Peter Keller' }
  const CLEARED: StockItemRead = { ...MARKED, notForListingAt: null, notForListingBy: null, notForListingByLabel: null, version: MARKED.version + 1 }
  const carRead = new RegExp(`^/inventory/stock-items/${ID}$`)

  it('a publish on AutoScout24 from the car page reads the car again: the mark the server cleared goes (KAN-1265 PR 6)', async () => {
    const user = userEvent.setup()
    let published = false
    const backend = install({
      media: PHOTO,
      extra: [
        { method: 'GET', match: carRead, handler: () => (published ? CLEARED : MARKED) },
        { method: 'GET', match: new RegExp(`^/inventory/stock-items/${ID}/publishing/autoscout24$`), handler: () => listing(published ? 'published' : 'not_published') },
        {
          method: 'POST',
          match: new RegExp(`^/inventory/stock-items/${ID}/publishing/autoscout24/publish$`),
          handler: () => { published = true; return listing('published') },
        },
      ],
    })
    renderPage()
    await screen.findByText('Wird nicht inseriert (Peter Keller, 01.12.2026).')

    await user.click(screen.getByRole('tab', { name: (n: string) => n.startsWith(i18n.t('stockDetail.tabs.publishing')) }))
    const reads = backend.callsTo(carRead, 'GET').length
    await user.click(await screen.findByRole('button', { name: 'Auf AutoScout24 publizieren' }))

    await waitFor(() => expect(backend.callsTo(carRead, 'GET').length).toBeGreaterThan(reads))
    await waitFor(() => expect(screen.queryByText(/Wird nicht inseriert \(/)).not.toBeInTheDocument())
  })

  it('listing the car on the website reads the car again: the mark the server cleared goes (KAN-1265 PR 6)', async () => {
    const user = userEvent.setup()
    let listed = false
    const website = (isListed: boolean) => ({
      stockItemId: ID, isListed, listedAt: isListed ? '2026-12-23T10:00:00Z' : null, unlistedAt: null, version: isListed ? 2 : 1,
      blockingConditions: [], listingChecks: [],
    })
    const backend = install({
      media: PHOTO,
      extra: [
        { method: 'GET', match: carRead, handler: () => (listed ? CLEARED : MARKED) },
        { method: 'GET', match: new RegExp(`^/inventory/stock-items/${ID}/website-listing$`), handler: () => website(listed) },
        {
          method: 'POST',
          match: new RegExp(`^/inventory/stock-items/${ID}/website-listing/publish$`),
          handler: () => { listed = true; return website(true) },
        },
      ],
    })
    renderPage()
    await screen.findByText('Wird nicht inseriert (Peter Keller, 01.12.2026).')

    await user.click(screen.getByRole('tab', { name: (n: string) => n.startsWith(i18n.t('stockDetail.tabs.publishing')) }))
    const reads = backend.callsTo(carRead, 'GET').length
    await user.click(await screen.findByRole('button', { name: i18n.t('stockDetail.publishing.website.publish') }))

    await waitFor(() => expect(backend.callsTo(carRead, 'GET').length).toBeGreaterThan(reads))
    await waitFor(() => expect(screen.queryByText(/Wird nicht inseriert \(/)).not.toBeInTheDocument())
  })

  it('a role without the rights sees the points without their steps', async () => {
    install({ item: ORDERED, writable: [] })
    renderPage()

    const region = await box()
    expect(rowsOf(region)).toEqual(['notBought', 'noPrice', 'noPhotos', 'notPublished'])
    expect(within(region).getAllByRole('button').map((b) => b.textContent)).toEqual(['Zuklappen'])
  })

  it('a role that may only publish: the first step in the box is the filled one', async () => {
    install({ item: ORDERED, writable: ['marketplace_publishing'] })
    renderPage()

    const region = await box()
    const variants = within(region).getAllByRole('button').filter((b) => b.hasAttribute('data-variant'))
    expect(variants.map((b) => [b.textContent, b.getAttribute('data-variant')])).toEqual([
      ['Fotos hinzufügen', 'filled'],
      ['Auf AutoScout24 publizieren', 'outline'],
    ])
  })

  it('a listing whose last transfer failed is an open point, not «bereit für den Verkauf»; its step opens the Publikation tab, for every role', async () => {
    const user = userEvent.setup()
    // A failed transfer is ours to say (no connection here), never «AutoScout24 refused it».
    install({
      media: PHOTO,
      publishing: { ...listing('published'), transmissionStatus: 'failed', lastTransmissionError: 'No autoscout24 connection configured for this dealership.' },
      writable: [],
    })
    renderPage()

    const region = await box()
    expect(rowsOf(region)).toEqual(['publishFailed'])
    expect(row(region, 'publishFailed')).toHaveTextContent(
      'Publikation fehlgeschlagenDie letzte Übermittlung an AutoScout24 ist fehlgeschlagen. Der Grund steht unter «Fotos & Inserat».',
    )
    expect(screen.queryByText(/Keine offenen Punkte/)).not.toBeInTheDocument()
    await user.click(within(region).getByRole('button', { name: 'Inserat öffnen' }))
    await waitFor(() => expect(screen.getByRole('tab', { name: (n: string) => n.startsWith(i18n.t('stockDetail.tabs.publishing')) })).toHaveAttribute('aria-selected', 'true'))
  })

  it('«Auf AutoScout24 publizieren» with conditions open says what is missing and sends nothing', async () => {
    const user = userEvent.setup()
    const backend = install({ media: PHOTO, publishing: listing('not_published', [PHOTOS_MISSING, COLOUR_MISSING]) })
    renderPage()

    const region = await box()
    await user.click(within(region).getByRole('button', { name: 'Auf AutoScout24 publizieren' }))
    expect(within(region).getByRole('alert')).toHaveTextContent('Noch nicht möglich, es fehlt: Fotos, Aussenfarbe.')
    expect(backend.callsTo(/\/publish$/, 'POST')).toHaveLength(0)
  })

  it('with nothing blocking it publishes with a key, and the listing is read again', async () => {
    const user = userEvent.setup()
    const backend = install({ media: PHOTO, publishing: listing('not_published') })
    renderPage()

    await user.click(within(await box()).getByRole('button', { name: 'Auf AutoScout24 publizieren' }))
    await waitFor(() => expect(backend.callsTo(/\/publish$/, 'POST')).toHaveLength(1))
    expect(backend.callsTo(/\/publish$/, 'POST')[0].headers.get('Idempotency-Key')).toBeTruthy()
    // Published now: nothing is open any more.
    expect(await screen.findByText('Keine offenen Punkte. Das Fahrzeug ist bereit für den Verkauf.')).toBeInTheDocument()
  })

  it('each step opens where its work is: the photos\' tab, the purchase on the page, the price in place', async () => {
    const user = userEvent.setup()
    install({ item: ORDERED })
    renderPage()

    await user.click(within(await box()).getByRole('button', { name: 'Fotos hinzufügen' }))
    await waitFor(() => expect(screen.getByRole('tab', { name: (n: string) => n.startsWith(i18n.t('stockDetail.tabs.publishing')) })).toHaveAttribute('aria-selected', 'true'))

    // KAN-1265 PR 10: the purchase on the page itself, in place of the box and the tabs.
    await user.click(within(await box()).getByRole('button', { name: 'Einkauf erfassen' }))
    expect(await screen.findByRole('region', { name: 'Einkauf erfassen' })).toBeInTheDocument()
    expect(screen.queryByRole('tablist')).toBeNull()
    cleanup()

    install({ item: { ...BOUGHT, effectivePrice: null } })
    renderPage(`/stock/${ID}?tab=publishing`)
    await user.click(within(await box()).getByRole('button', { name: 'Verkaufspreis setzen' }))
    // KAN-1265 PR 3: on the page, above the box, on the tab the user is on.
    const card = await screen.findByRole('region', { name: i18n.t('stockDetail.hero.price.caption') })
    expect(within(card).getByRole('textbox', { name: i18n.t('stockDetail.priceInPlace.field') })).toHaveFocus()
    expect(screen.getByRole('tab', { name: (n: string) => n.startsWith(i18n.t('stockDetail.tabs.publishing')) })).toHaveAttribute('aria-selected', 'true')
  })

  it('none left: the green line with «Offerte erstellen»; without it for a role that may not create offers', async () => {
    install({ media: PHOTO, publishing: listing('published') })
    renderPage()

    const done = await greenLine()
    expect(done).toHaveTextContent('Keine offenen Punkte. Das Fahrzeug ist bereit für den Verkauf.')
    expect(within(done).getByRole('button', { name: 'Offerte erstellen' })).toHaveAttribute('data-variant', 'filled')
    expect(screen.queryByRole('region', { name: /offene/ })).not.toBeInTheDocument()
    cleanup()

    install({ media: PHOTO, publishing: listing('published'), writable: ['stock_items'] })
    renderPage()
    expect(within(await greenLine()).queryByRole('button')).not.toBeInTheDocument()
  })

  it('«Offerte erstellen» on the green line waits, loading, while a deal is being created, the header\'s contract too', async () => {
    const user = userEvent.setup()
    install({ media: PHOTO, publishing: listing('published'), extra: [{ method: 'POST', match: /^\/sales\/offers$/, handler: () => new Promise(() => {}) }] })
    renderPage()

    const step = within(await greenLine()).getByRole('button', { name: 'Offerte erstellen' })
    await user.click(step)
    // In flight: Mantine's loading (the one disable the forms ruling allows).
    await waitFor(() => expect(step).toHaveAttribute('data-loading', 'true'))
    cleanup()

    // The header's «Vertrag erstellen» in flight: the offer step waits for it too, and sends nothing
    // (the row menu's creatingDeal: one car, one deal at a time).
    const backend = install({ media: PHOTO, publishing: listing('published'), extra: [{ method: 'POST', match: /^\/sales\/contracts$/, handler: () => new Promise(() => {}) }] })
    renderPage()
    const offer = within(await greenLine()).getByRole('button', { name: 'Offerte erstellen' })
    await user.click(screen.getByRole('button', { name: i18n.t('stockDetail.actions.createContract') }))
    await waitFor(() => expect(backend.callsTo(/^\/sales\/contracts$/, 'POST')).toHaveLength(1))
    await waitFor(() => expect(offer).toHaveAttribute('data-loading', 'true'))
    fireEvent.click(offer)
    expect(backend.callsTo(/^\/sales\/offers$/, 'POST')).toHaveLength(0)
  })

  it('inside the offer workspace (embedded) the green line has no «Offerte erstellen»', async () => {
    install({ media: PHOTO, publishing: listing('published') })
    renderWithProviders(<StockDetailContent stockItemId={ID} embedded />)

    const done = await greenLine()
    expect(done).toHaveTextContent('Keine offenen Punkte.')
    expect(within(done).queryByRole('button')).not.toBeInTheDocument()
  })

  it('a car that has left stock shows neither the box nor the green line', async () => {
    const backend = install({ item: { ...BOUGHT, effectivePrice: null, leftStockAt: '2026-12-10T10:00:00Z' } })
    renderPage()

    await screen.findByTestId('car-hero')
    // Both reads answered (the box would be up by now), yet nothing shows.
    await waitFor(() => expect(backend.callsTo(/\/publishing\/autoscout24$/, 'GET').length).toBeGreaterThan(0))
    await waitFor(() => expect(backend.callsTo(/\/media$/, 'GET').length).toBeGreaterThan(0))
    await new Promise((resolve) => setTimeout(resolve, 50))
    expect(screen.queryByRole('region', { name: /offene/ })).not.toBeInTheDocument()
    expect(screen.queryByRole('status')).not.toBeInTheDocument()
  })

  it('claims nothing while a read is on its way, and never «keine offenen Punkte» from a refused read', async () => {
    let answer: (value: unknown) => void = () => {}
    const backend = install({ media: PHOTO, publishing: () => new Promise((resolve) => (answer = resolve)) })
    renderPage()

    await screen.findByTestId('car-hero')
    await waitFor(() => expect(backend.callsTo(/\/publishing\/autoscout24$/, 'GET').length).toBeGreaterThan(0))
    expect(screen.queryByRole('region', { name: /offene/ })).not.toBeInTheDocument()
    expect(screen.queryByText(/Keine offenen Punkte/)).not.toBeInTheDocument()
    answer(listing('published'))
    expect(await screen.findByText(/Keine offenen Punkte/)).toBeInTheDocument()
    cleanup()

    // A car with points known already shows no box either until every read is in.
    const second = install({ item: ORDERED, publishing: () => new Promise((resolve) => (answer = resolve)) })
    renderPage()
    await screen.findByTestId('car-hero')
    await waitFor(() => expect(second.callsTo(/\/publishing\/autoscout24$/, 'GET').length).toBeGreaterThan(0))
    expect(screen.queryByRole('region', { name: /offene/ })).not.toBeInTheDocument()
    answer(listing('not_published'))
    expect(rowsOf(await box())).toEqual(['notBought', 'noPrice', 'noPhotos', 'notPublished'])
    cleanup()

    // The publishing routes answer 404 to a Betrieb without the sales module.
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    install({ media: PHOTO, publishing: () => status(404, { error: { code: 'not_found', message: 'Not found' } }) })
    renderWithProviders(
      <Routes>
        <Route path="/stock/:id" element={<StockDetailPage />} />
      </Routes>,
      { route: `/stock/${ID}`, queryClient },
    )
    await screen.findByTestId('car-hero')
    await waitFor(() => expect(queryClient.getQueryState(['stock-item', ID, 'publishing', 'autoscout24'])?.status).toBe('error'))
    await waitFor(() => expect(queryClient.getQueryState(['stock-item', ID, 'media'])?.status).toBe('success'))
    expect(screen.queryByText(/Keine offenen Punkte/)).not.toBeInTheDocument()
  })
})
