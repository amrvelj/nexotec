// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { cleanup, fireEvent, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { ALL_ENTITLEMENTS, installFakeBackend, status, type FakeRoute } from '../../../test/fakeBackend'
import type { PublishingRead, StockItemRead } from '../../../api/types'
import { StockDetailPage } from './StockDetailPage'

// KAN-1263 (Anto's rulings of 22.12.2026): the car page shows «Letzte MFK», «Vorbesitzer» and
// «Serviceheft lückenlos» for an Occasion only (Anto, 23.12.2026), and «Interne Bemerkung» for every
// car; a role that may write the stock item corrects them in place — the page's inline edit,
// the stock PATCH with If-Match. Every other condition has none of the three, in display or in edit.

const ID = 'st-used'
const USED: StockItemRead = {
  id: ID, stockNumber: 'S-000412', vehicleLabel: 'Škoda Octavia Combi 2.0 TDI', vin: 'TMBJJ7NE5L0012345', vehicleId: null,
  condition: 'used', conditionChangeTargets: [], lifecycleStatus: 'in_stock', reservationState: 'none', bodyStyle: null, exteriorColour: null,
  odometerKm: 74800, firstRegistrationDate: '2021-03-15', basePrice: null, listPrice: null, effectivePrice: '24900.00',
  notionalInputTaxApplicable: null, notionalInputTaxRate: null, notionalInputTaxAmount: null,
  notionalInputTaxOverridden: false, purchasePrice: '19000.00', purchaseDate: '2026-11-02', purchaseInvoiceRef: null,
  supplierContactId: null, supplierLabel: null, supplierIsVatRegistered: null, orderDate: null, expectedDelivery: null,
  inStockAt: '2026-11-02T10:00:00Z', leftStockAt: null, notForListingAt: null, notForListingBy: null, notForListingByLabel: null, pipelineRef: null, locationId: null, locationLabel: null,
  valuationRefId: null, valuationRefSource: null, valuationRefAmount: null, valuationRefValuedAt: null,
  isInvoiceable: true, version: 3, createdAt: '2026-12-01T10:00:00Z', updatedAt: '2026-12-20T09:00:00Z',
  lastMfkDate: '2025-03-14', previousOwnerCount: 2, serviceBookComplete: true, internalNote: 'Zweiter Schlüssel fehlt.\nWinterräder im Lager.',
}
const USED_EMPTY: StockItemRead = { ...USED, lastMfkDate: null, previousOwnerCount: null, serviceBookComplete: null, internalNote: null }
const NEW_CAR: StockItemRead = {
  ...USED_EMPTY, condition: 'new', odometerKm: null, firstRegistrationDate: null, internalNote: 'Kommt mit Dachträger ab Werk.',
}
const ALL_RIGHTS = ['stock_items', 'stock_acquisition', 'marketplace_publishing', 'sales_offers', 'sales_contracts']
const ITEM_PATH = new RegExp(`^/inventory/stock-items/${ID}$`)

function install(item: StockItemRead, writable: string[] = ALL_RIGHTS) {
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
        readableModules: (['stock', 'sales', 'valuations', 'contacts', 'vehicles'] as const).map((module) => ({ module, withPrices: true })),
      }),
    },
    { method: 'GET', match: /\/me\/preferences\//, handler: () => ({ payload: {} }) },
    { method: 'GET', match: /\/reference-data/, handler: () => ({ items: [], nextCursor: null }) },
    { method: 'GET', match: ITEM_PATH, handler: () => current },
    {
      method: 'PATCH',
      match: ITEM_PATH,
      handler: (req) => (current = { ...current, ...(req.body as Partial<StockItemRead>), version: current.version + 1 }),
    },
    { method: 'GET', match: new RegExp(`^/inventory/stock-items/${ID}/ledger-entries$`), handler: () => ({ items: [] }) },
    { method: 'GET', match: new RegExp(`^/inventory/stock-items/${ID}/media$`), handler: () => [] },
    { method: 'GET', match: new RegExp(`^/inventory/stock-items/${ID}/equipment$`), handler: () => ({ ausstattungCodes: [], extras: [], eigenschaften: [] }) },
    {
      method: 'GET',
      match: new RegExp(`^/inventory/stock-items/${ID}/publishing/autoscout24$`),
      handler: () =>
        ({
          id: 'pub-1', stockItemId: ID, channel: 'autoscout24', state: 'not_published', transmissionStatus: 'transmitted', lastPublishedAt: null,
          lastAttemptedAt: null, lastTransmissionError: null, blockingConditions: [], bemerkungen: null, haendlerbemerkungen: null,
          pdfDocumentRef: null, youtubeUrl: null, zusatztitel: null, zustandsbeschreibung: null, version: 1,
        }) as PublishingRead,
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
const LAST_MFK = T('stockDetail.usedCar.lastMfk')
const PREVIOUS_OWNERS = T('stockDetail.usedCar.previousOwners')
const SERVICE_BOOK = T('stockDetail.usedCar.serviceBook')
const INTERNAL_NOTE = T('stockDetail.usedCar.internalNote')
const USED_CAR_FACTS = [LAST_MFK, PREVIOUS_OWNERS, SERVICE_BOOK]
const edit = (label: string) => T('common.editField', { field: label })

/** The value drawn under a label of the Details tab (the kit's label-above-value cell). */
const cell = (label: string) => screen.getByText(label).parentElement as HTMLElement
const note = () => screen.findByTestId('stock-detail-internal-note')
const patches = (backend: ReturnType<typeof install>) => backend.callsTo(ITEM_PATH, 'PATCH')

afterEach(() => {
  cleanup()
  window.localStorage.clear()
})

describe("StockDetailPage — the used car's facts (KAN-1263)", () => {
  it('the labels are the ruled German words', () => {
    expect([LAST_MFK, PREVIOUS_OWNERS, SERVICE_BOOK, INTERNAL_NOTE]).toEqual([
      'Letzte MFK',
      'Vorbesitzer',
      'Serviceheft lückenlos',
      'Interne Bemerkung',
    ])
  })

  it('a used car shows the three facts and the internal remark with their values, the remark last and marked internal', async () => {
    install(USED)
    renderPage()
    const remark = await note()
    expect(cell(LAST_MFK)).toHaveTextContent('14.03.2025')
    expect(cell(PREVIOUS_OWNERS)).toHaveTextContent(/^Vorbesitzer2$/)
    expect(cell(SERVICE_BOOK)).toHaveTextContent(T('common.yes'))
    expect(remark).toHaveTextContent('Zweiter Schlüssel fehlt.')
    expect(remark).toHaveTextContent('Winterräder im Lager.')
    expect(remark).toHaveTextContent(T('stockDetail.hero.price.internal'))
    // The facts follow the VIN in the spec grid; the remark is the block after them.
    const order = (a: HTMLElement, b: HTMLElement) => a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING
    expect(order(screen.getByText(T('stockDetail.spec.vin')), screen.getByText(LAST_MFK))).toBeTruthy()
    expect(order(screen.getByText(LAST_MFK), screen.getByText(PREVIOUS_OWNERS))).toBeTruthy()
    expect(order(screen.getByText(PREVIOUS_OWNERS), screen.getByText(SERVICE_BOOK))).toBeTruthy()
    expect(order(screen.getByText(SERVICE_BOOK), remark)).toBeTruthy()
  })

  it('«Serviceheft lückenlos» says «Nein» for a book with gaps', async () => {
    install({ ...USED, serviceBookComplete: false })
    renderPage()
    await note()
    expect(cell(SERVICE_BOOK)).toHaveTextContent(T('common.no'))
  })

  it("a used car without the facts shows each with the page's empty mark", async () => {
    install(USED_EMPTY)
    renderPage()
    const remark = await note()
    for (const label of USED_CAR_FACTS) expect(cell(label)).toHaveTextContent(T('common.notSet'))
    expect(within(remark).getByText(T('common.notSet'))).toBeInTheDocument()
  })

  it('a new car shows the internal remark and none of the three facts, in display or in edit', async () => {
    install({ ...NEW_CAR, lastMfkDate: '2025-03-14', previousOwnerCount: 2, serviceBookComplete: true })
    renderPage()
    const remark = await note()
    expect(remark).toHaveTextContent('Kommt mit Dachträger ab Werk.')
    expect(within(remark).getByRole('button', { name: edit(INTERNAL_NOTE) })).toBeInTheDocument()
    for (const label of USED_CAR_FACTS) {
      expect(screen.queryByText(label)).not.toBeInTheDocument()
      expect(screen.queryByRole('button', { name: edit(label) })).not.toBeInTheDocument()
    }
  })

  // Anto, 23.12.2026: the three facts are an Occasion's; a demo car and a day registration have the note only.
  it.each(['demo', 'tagesz'] as const)('a %s car is no Occasion: the note, none of the three facts', async (condition) => {
    install({ ...USED, condition })
    renderPage()
    await note()
    for (const label of USED_CAR_FACTS) {
      expect(screen.queryByText(label)).not.toBeInTheDocument()
      expect(screen.queryByRole('button', { name: edit(label) })).not.toBeInTheDocument()
    }
  })

  it('a corrected MFK date goes as the stock PATCH with If-Match', async () => {
    const user = userEvent.setup()
    const backend = install(USED)
    renderPage()
    await note()
    await user.click(screen.getByRole('button', { name: edit(LAST_MFK) }))
    const input = screen.getByLabelText(LAST_MFK)
    expect(input).toHaveValue('2025-03-14')
    fireEvent.change(input, { target: { value: '2024-05-01' } })
    await user.keyboard('{Enter}')
    await waitFor(() => expect(patches(backend)).toHaveLength(1))
    expect(patches(backend)[0].body).toEqual({ lastMfkDate: '2024-05-01' })
    expect(patches(backend)[0].headers.get('If-Match')).toBe('3')
    await waitFor(() => expect(cell(LAST_MFK)).toHaveTextContent('01.05.2024'))
  })

  it('each fact is saved under its own field, with the version the page holds', async () => {
    const user = userEvent.setup()
    const backend = install(USED_EMPTY)
    renderPage()
    const remark = await note()

    await user.click(screen.getByRole('button', { name: edit(PREVIOUS_OWNERS) }))
    await user.type(screen.getByRole('textbox', { name: PREVIOUS_OWNERS }), '0{Enter}')
    await waitFor(() => expect(patches(backend)).toHaveLength(1))
    expect(patches(backend)[0].body).toEqual({ previousOwnerCount: 0 })
    expect(patches(backend)[0].headers.get('If-Match')).toBe('3')

    await user.click(screen.getByRole('button', { name: edit(SERVICE_BOOK) }))
    await user.click(screen.getByRole('textbox', { name: SERVICE_BOOK }))
    await user.click(await screen.findByRole('option', { name: T('common.no') }))
    await waitFor(() => expect(patches(backend)).toHaveLength(2))
    expect(patches(backend)[1].body).toEqual({ serviceBookComplete: false })
    expect(patches(backend)[1].headers.get('If-Match')).toBe('4')

    await user.click(within(remark).getByRole('button', { name: edit(INTERNAL_NOTE) }))
    // Enter is a new line in the remark; leaving the field saves it, trimmed.
    await user.type(screen.getByRole('textbox', { name: INTERNAL_NOTE }), '  Erste Zeile{Enter}Zweite Zeile ')
    await user.tab()
    await waitFor(() => expect(patches(backend)).toHaveLength(3))
    expect(patches(backend)[2].body).toEqual({ internalNote: 'Erste Zeile\nZweite Zeile' })
    expect(patches(backend)[2].headers.get('If-Match')).toBe('5')
  })

  it('an emptied value is sent as null', async () => {
    const user = userEvent.setup()
    const backend = install(USED)
    renderPage()
    const remark = await note()

    await user.click(screen.getByRole('button', { name: edit(LAST_MFK) }))
    fireEvent.change(screen.getByLabelText(LAST_MFK), { target: { value: '' } })
    await user.keyboard('{Enter}')
    await waitFor(() => expect(patches(backend)).toHaveLength(1))
    expect(patches(backend)[0].body).toEqual({ lastMfkDate: null })

    await user.click(screen.getByRole('button', { name: edit(PREVIOUS_OWNERS) }))
    await user.clear(screen.getByRole('textbox', { name: PREVIOUS_OWNERS }))
    await user.keyboard('{Enter}')
    await waitFor(() => expect(patches(backend)).toHaveLength(2))
    expect(patches(backend)[1].body).toEqual({ previousOwnerCount: null })

    await user.click(screen.getByRole('button', { name: edit(SERVICE_BOOK) }))
    const select = screen.getByRole('textbox', { name: SERVICE_BOOK })
    // Mantine's clear button sits beside the field.
    await user.click((select.closest('.mantine-Select-root') as HTMLElement).querySelector('button') as HTMLElement)
    await waitFor(() => expect(patches(backend)).toHaveLength(3))
    expect(patches(backend)[2].body).toEqual({ serviceBookComplete: null })

    await user.click(within(remark).getByRole('button', { name: edit(INTERNAL_NOTE) }))
    await user.clear(screen.getByRole('textbox', { name: INTERNAL_NOTE }))
    await user.tab()
    await waitFor(() => expect(patches(backend)).toHaveLength(4))
    expect(patches(backend)[3].body).toEqual({ internalNote: null })
  })

  it('an MFK date in the future is refused at the field and nothing is sent', async () => {
    const user = userEvent.setup()
    const backend = install(USED)
    renderPage()
    await note()
    await user.click(screen.getByRole('button', { name: edit(LAST_MFK) }))
    fireEvent.change(screen.getByLabelText(LAST_MFK), { target: { value: '2999-01-01' } })
    await user.keyboard('{Enter}')
    expect(await screen.findByRole('alert')).toHaveTextContent(T('apiRefusal.reasons.last_mfk_date_in_future'))
    expect(screen.getByLabelText(LAST_MFK)).toHaveValue('2999-01-01')
    expect(patches(backend)).toHaveLength(0)
  })

  it.each(['100', '-1', '1.5', 'zwei'])('«Vorbesitzer» %s is refused at the field: digits only, 0 to 99', async (typed) => {
    const user = userEvent.setup()
    const backend = install(USED_EMPTY)
    renderPage()
    await note()
    await user.click(screen.getByRole('button', { name: edit(PREVIOUS_OWNERS) }))
    await user.type(screen.getByRole('textbox', { name: PREVIOUS_OWNERS }), `${typed}{Enter}`)
    expect(await screen.findByRole('alert')).toHaveTextContent(T('stockDetail.usedCar.previousOwnersInvalid'))
    expect(screen.getByRole('textbox', { name: PREVIOUS_OWNERS })).toHaveValue(typed)
    expect(patches(backend)).toHaveLength(0)
  })

  it('a remark above 1000 characters is refused at the field; 1000 are saved', async () => {
    const user = userEvent.setup()
    const backend = install(USED_EMPTY)
    renderPage()
    const remark = await note()
    await user.click(within(remark).getByRole('button', { name: edit(INTERNAL_NOTE) }))
    const field = screen.getByRole('textbox', { name: INTERNAL_NOTE })
    fireEvent.change(field, { target: { value: 'a'.repeat(1001) } })
    await user.keyboard('{Control>}{Enter}{/Control}')
    expect(await screen.findByRole('alert')).toHaveTextContent(T('stockDetail.usedCar.internalNoteTooLong', { max: 1000 }))
    expect(patches(backend)).toHaveLength(0)
    fireEvent.change(screen.getByRole('textbox', { name: INTERNAL_NOTE }), { target: { value: 'a'.repeat(1000) } })
    await user.keyboard('{Control>}{Enter}{/Control}')
    await waitFor(() => expect(patches(backend)).toHaveLength(1))
    expect(patches(backend)[0].body).toEqual({ internalNote: 'a'.repeat(1000) })
  })

  it('a value left as it stands is not written again', async () => {
    const user = userEvent.setup()
    const backend = install(USED)
    renderPage()
    await note()
    await user.click(screen.getByRole('button', { name: edit(PREVIOUS_OWNERS) }))
    await user.keyboard('{Enter}')
    await waitFor(() => expect(screen.getByRole('button', { name: edit(PREVIOUS_OWNERS) })).toBeInTheDocument())
    expect(patches(backend)).toHaveLength(0)
  })

  it('without the right to write the stock item the values are read, with nothing to edit', async () => {
    install(USED, ALL_RIGHTS.filter((right) => right !== 'stock_items'))
    renderPage()
    const remark = await note()
    expect(cell(LAST_MFK)).toHaveTextContent('14.03.2025')
    expect(cell(PREVIOUS_OWNERS)).toHaveTextContent('2')
    expect(cell(SERVICE_BOOK)).toHaveTextContent(T('common.yes'))
    expect(remark).toHaveTextContent('Zweiter Schlüssel fehlt.')
    for (const label of [...USED_CAR_FACTS, INTERNAL_NOTE]) {
      expect(screen.queryByRole('button', { name: edit(label) })).not.toBeInTheDocument()
    }
    expect(remark.querySelector('[data-inline-edit-pencil]')).toBeNull()
  })

  it('the server\'s refusal of a future MFK date has a sentence in every language', () => {
    for (const lng of ['de', 'fr', 'it', 'en']) {
      const text = i18n.t('apiRefusal.reasons.last_mfk_date_in_future', { lng })
      expect(text).not.toMatch(/MISSING|last_mfk_date_in_future/)
    }
  })
})
