// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { cleanup, fireEvent, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { ALL_ENTITLEMENTS, installFakeBackend, status, type FakeRoute } from '../../../test/fakeBackend'
import { pickSupplier, SUPPLIER, supplierSearchRoute, fillTakeOver } from '../../../test/purchaseSupplier'
import type { PurchaseDraftRead, StockItemRead } from '../../../api/types'
import { StockDetailPage } from './StockDetailPage'

// KAN-1265 PR 13b (ADR-456; Anto, 26.12.2026, rulings oo, pp, qq, rr, ss, tt, uu): the purchase begun and
// left. «Später weitermachen» saves the form as the car's draft and leaves; «Abbrechen» stays beside it; the
// open point then names who began it and when, «Einkauf weiter erfassen» resumes it, «Entwurf verwerfen»
// (asked first) removes it — on the open point and in the resumed purchase.

const ID = 'st-1265-13'
const NOW = '2026-12-26T09:00:00Z'
const ITEM: StockItemRead = {
  id: ID, stockNumber: 'S-001013', vehicleLabel: 'VW Golf 1.5 TSI', vin: null, vehicleId: null,
  condition: 'used', conditionChangeTargets: [], lifecycleStatus: 'pipeline', reservationState: 'none', bodyStyle: null, exteriorColour: null,
  odometerKm: null, firstRegistrationDate: null, basePrice: null, listPrice: null, effectivePrice: null,
  notionalInputTaxApplicable: null, notionalInputTaxRate: null, notionalInputTaxAmount: null,
  notionalInputTaxOverridden: false, purchasePrice: null, purchaseDate: null, purchaseInvoiceRef: null,
  supplierContactId: null, supplierLabel: null, supplierIsVatRegistered: null, orderDate: null, expectedDelivery: null,
  inStockAt: null, leftStockAt: null, notForListingAt: null, notForListingBy: null, notForListingByLabel: null, pipelineRef: null, locationId: null, locationLabel: null,
  valuationRefId: null, valuationRefSource: null, valuationRefAmount: null, valuationRefValuedAt: null,
  isInvoiceable: false, version: 4, createdAt: NOW, updatedAt: NOW, configurationId: null, purchaseDraft: null,
}
const STARTED = '2026-12-20T15:30:00Z'
const DRAFT: PurchaseDraftRead = {
  version: 3, startedAt: STARTED, startedBy: 'u-2', startedByLabel: 'Peter Keller', updatedAt: STARTED, updatedBy: 'u-2',
  supplierContactId: SUPPLIER.id, supplierLabel: 'Hans Muster', supplierIsVatRegistered: true,
  purchasePrice: '18500.00', additionalCosts: '450.00', purchaseDate: '2026-12-20', purchaseInvoiceRef: 'R-77',
  vin: 'WVWZZZ1KZAW0', odometerKm: 61000, keyCount: 1, tyres: 'summer_and_winter', takeOverCondition: 'Delle links',
}
const WITH_DRAFT: StockItemRead = {
  ...ITEM,
  purchaseDraft: { version: DRAFT.version, startedAt: STARTED, startedBy: 'u-2', startedByLabel: 'Peter Keller', updatedAt: STARTED },
}

interface Call { method: string; body: unknown; ifMatch: string | null }

function install(item: StockItemRead, opts: { draft?: PurchaseDraftRead | null; put?: FakeRoute['handler'] } = {}) {
  let current = item
  let draft = opts.draft ?? null
  const calls: Call[] = []
  const page = { items: [], nextCursor: null, total: 0, totalIsEstimate: false }
  const routes: FakeRoute[] = [
    {
      method: 'GET',
      match: /\/auth\/me$/,
      handler: () => ({
        user: { id: 'u-1', firstName: 'Mia', lastName: 'Muster', email: 'mia@example.ch', accessRoles: ['inventory'], isDealerManager: false },
        activeDealership: { id: 'dealership-1', legalName: 'Test Motors AG' },
        memberships: [{ id: 'dealership-1', legalName: 'Test Motors AG' }],
        entitlements: ALL_ENTITLEMENTS,
        writableCapabilities: ['configurations', 'stock_items', 'stock_acquisition', 'marketplace_publishing'],
      }),
    },
    supplierSearchRoute(),
    { method: 'GET', match: new RegExp(`^/contacts/${SUPPLIER.id}$`), handler: () => SUPPLIER },
    { method: 'GET', match: /\/reference-data\//, handler: () => ({ items: [], nextCursor: null }) },
    { method: 'GET', match: new RegExp(`^/inventory/stock-items/${ID}$`), handler: () => current },
    {
      method: 'GET',
      match: new RegExp(`^/inventory/stock-items/${ID}/purchase-draft$`),
      handler: () => (draft ? draft : status(404, { error: { code: 'not_found', message: 'Not found', details: {} } })),
    },
    {
      method: 'PUT',
      match: new RegExp(`^/inventory/stock-items/${ID}/purchase-draft$`),
      handler: (req) => {
        calls.push({ method: 'PUT', body: req.body, ifMatch: req.headers.get('If-Match') })
        if (opts.put) return opts.put(req)
        // The server's If-Match: the held draft's version, 0 while none is held.
        const held = draft?.version ?? 0
        if (req.headers.get('If-Match') !== String(held)) {
          return status(409, { error: { code: 'conflict', message: 'Version conflict', details: { currentVersion: held } } })
        }
        draft = { ...DRAFT, ...(req.body as object), version: Number(req.headers.get('If-Match')) + 1, startedByLabel: 'Mia Muster', startedAt: NOW } as PurchaseDraftRead
        current = { ...current, purchaseDraft: { version: draft.version, startedAt: NOW, startedBy: 'u-1', startedByLabel: 'Mia Muster', updatedAt: NOW } }
        return draft
      },
    },
    {
      method: 'DELETE',
      match: new RegExp(`^/inventory/stock-items/${ID}/purchase-draft$`),
      handler: (req) => {
        calls.push({ method: 'DELETE', body: undefined, ifMatch: req.headers.get('If-Match') })
        draft = null
        current = { ...current, purchaseDraft: null }
        return status(204)
      },
    },
    { method: 'GET', match: new RegExp(`^/inventory/stock-items/${ID}/earlier-odometer$`), handler: () => ({ km: null, source: null }) },
    { method: 'GET', match: new RegExp(`^/inventory/stock-items/${ID}/ledger-entries$`), handler: () => ({ items: [] }) },
    { method: 'GET', match: new RegExp(`^/inventory/stock-items/${ID}/media$`), handler: () => [] },
    { method: 'GET', match: new RegExp(`^/inventory/stock-items/${ID}/history$`), handler: () => ({ items: [] }) },
    { method: 'GET', match: new RegExp(`^/inventory/stock-items/${ID}/equipment$`), handler: () => ({ ausstattungCodes: [], extras: [], eigenschaften: [] }) },
    {
      method: 'GET',
      match: new RegExp(`^/inventory/stock-items/${ID}/publishing/autoscout24$`),
      handler: () => ({
        id: 'pub-1', stockItemId: ID, channel: 'autoscout24', state: 'not_published', transmissionStatus: 'transmitted',
        lastPublishedAt: null, lastAttemptedAt: null, lastTransmissionError: null, blockingConditions: [], bemerkungen: null,
        haendlerbemerkungen: null, pdfDocumentRef: null, youtubeUrl: null, zusatztitel: null, zustandsbeschreibung: null, version: 1,
      }),
    },
    { method: 'GET', match: /^\/sales\/offers$/, handler: () => page },
    { method: 'GET', match: /^\/sales\/contracts$/, handler: () => page },
  ]
  installFakeBackend(routes)
  // A colleague's «Später weitermachen» on another screen: the car and the draft as they then read.
  const colleagueSaves = () => {
    draft = DRAFT
    current = WITH_DRAFT
  }
  return { calls, colleagueSaves }
}

function renderPage() {
  return renderWithProviders(
    <Routes>
      <Route path="/stock/:id" element={<StockDetailPage />} />
    </Routes>,
    { route: `/stock/${ID}` },
  )
}

const t = (key: string, options?: Record<string, unknown>) => i18n.t(key, options)
const purchase = () => screen.queryByRole('region', { name: t('stockDetail.purchase.inPlace.title') })
const bar = () => document.querySelector('[data-process-bar]') as HTMLElement
const notBought = async () =>
  (await waitFor(() => {
    const found = document.querySelector('[data-open-point="notBought"]')
    expect(found).not.toBeNull()
    return found
  })) as HTMLElement
const textbox = (key: string) => screen.getByRole('textbox', { name: (n) => n.startsWith(t(key)) }) as HTMLInputElement

async function openFrom(user: ReturnType<typeof userEvent.setup>, stepKey: string) {
  await user.click(await within(await notBought()).findByRole('button', { name: t(stepKey) }))
  return (await screen.findByRole('region', { name: t('stockDetail.purchase.inPlace.title') })) as HTMLElement
}

afterEach(async () => {
  cleanup()
  await i18n.changeLanguage('de')
})

describe('StockDetailPage — the purchase draft «Später weitermachen» (KAN-1265 PR 13b)', () => {
  it('«Später weitermachen» saves what was typed as the car\'s draft and leaves; the open point then resumes it', async () => {
    const user = userEvent.setup()
    const { calls } = install(ITEM)
    renderPage()
    await openFrom(user, 'stockDetail.purchase.recordButton')

    // Ruling ss: both ways out at the left of the bar.
    expect(within(bar()).getByRole('button', { name: t('common.cancel') })).toBeInTheDocument()
    await pickSupplier()
    fireEvent.change(textbox('stockDetail.purchase.fields.vin'), { target: { value: 'WVWZZZ1K' } })
    fillTakeOver("61'000")
    await user.click(within(bar()).getByRole('button', { name: t('stockDetail.purchase.draft.later') }))

    await waitFor(() => expect(purchase()).toBeNull())
    expect(calls).toHaveLength(1)
    expect(calls[0]).toMatchObject({
      method: 'PUT',
      ifMatch: '0',
      body: {
        supplierContactId: SUPPLIER.id,
        supplierIsVatRegistered: false,
        purchasePrice: null,
        vin: 'WVWZZZ1K',
        odometerKm: 61_000,
        keyCount: 2,
        tyres: 'summer_mounted',
        purchaseDate: expect.any(String),
      },
    })
    // Ruling rr: who began it and when, above the step «Einkauf weiter erfassen».
    const point = await notBought()
    await within(point).findByText(t('stockDetail.purchase.draft.started', { name: 'Mia Muster', date: '26.12.2026' }))
    expect(within(point).getByRole('button', { name: t('stockDetail.openPoints.notBought.resume') })).toBeInTheDocument()
  })

  it('the resumed purchase starts from the draft, names who began it, and leaves unasked and unsaved when nothing changed', async () => {
    const user = userEvent.setup()
    const { calls } = install(WITH_DRAFT, { draft: DRAFT })
    renderPage()
    const region = await openFrom(user, 'stockDetail.openPoints.notBought.resume')

    expect(within(region).getByText(t('stockDetail.purchase.draft.started', { name: 'Peter Keller', date: '20.12.2026' }))).toBeInTheDocument()
    expect(await within(region).findByTestId('purchase-supplier')).toHaveTextContent('Hans Muster')
    expect(textbox('stockDetail.purchase.fields.vin').value).toBe('WVWZZZ1KZAW0')
    expect(textbox('stockDetail.purchase.fields.purchaseInvoiceRef').value).toBe('R-77')
    expect((screen.getByTestId('mileage-input') as HTMLInputElement).value).toBe("61'000")
    // The VAT tick as the draft was left with it, against the contact's prefill (not registered).
    expect(screen.getByRole('checkbox', { name: (n) => n.includes(t('stockDetail.purchase.fields.supplierIsVatRegistered')) })).toBeChecked()

    await user.click(within(bar()).getByRole('button', { name: t('common.cancel') }))
    await waitFor(() => expect(purchase()).toBeNull())
    expect(screen.queryByText(t('common.discardQuestion.title'))).toBeNull()
    expect(calls).toHaveLength(0)
  })

  it('«Abbrechen» after a change asks «Eingaben verwerfen?» and leaves the draft as it was', async () => {
    const user = userEvent.setup()
    const { calls } = install(WITH_DRAFT, { draft: DRAFT })
    renderPage()
    await openFrom(user, 'stockDetail.openPoints.notBought.resume')
    fireEvent.change(textbox('stockDetail.purchase.fields.purchaseInvoiceRef'), { target: { value: 'R-78' } })

    await user.click(within(bar()).getByRole('button', { name: t('common.cancel') }))
    await user.click(await screen.findByRole('button', { name: t('common.discardQuestion.discard') }))
    await waitFor(() => expect(purchase()).toBeNull())
    expect(calls).toHaveLength(0)
  })

  it('«Später weitermachen» with nothing typed leaves without a draft', async () => {
    const user = userEvent.setup()
    const { calls } = install(ITEM)
    renderPage()
    await openFrom(user, 'stockDetail.purchase.recordButton')
    await user.click(within(bar()).getByRole('button', { name: t('stockDetail.purchase.draft.later') }))
    await waitFor(() => expect(purchase()).toBeNull())
    expect(calls).toHaveLength(0)
  })

  // KAN-1652: a lone «-» is no figure; saved, it would clear the amount the draft holds.
  it('a lone «-» over the resumed «Nebenkosten» is refused: nothing is saved, and the draft keeps its amount', async () => {
    const user = userEvent.setup()
    const { calls } = install(WITH_DRAFT, { draft: DRAFT })
    renderPage()
    await openFrom(user, 'stockDetail.openPoints.notBought.resume')
    const costs = textbox('stockDetail.purchase.fields.additionalCosts')
    expect(costs.value).toContain('450')
    await user.clear(costs)
    await user.type(costs, '-')
    await user.click(within(bar()).getByRole('button', { name: t('stockDetail.purchase.draft.later') }))

    expect(await screen.findByText(t('common.notYetANumber'))).toBeInTheDocument()
    expect(purchase()).not.toBeNull()
    expect(calls).toHaveLength(0)

    await user.clear(costs)
    await user.type(costs, '0.5')
    await user.click(within(bar()).getByRole('button', { name: t('stockDetail.purchase.draft.later') }))
    await waitFor(() => expect(purchase()).toBeNull())
    expect(calls[0]).toMatchObject({ method: 'PUT', ifMatch: '3', body: { additionalCosts: '0.5', purchasePrice: '18500' } })
  })

  it('a colleague\'s save meanwhile is said; the next press keeps this form with the version answered', async () => {
    const user = userEvent.setup()
    let first = true
    const { calls } = install(WITH_DRAFT, {
      draft: DRAFT,
      put: () => {
        if (first) {
          first = false
          return status(409, { error: { code: 'conflict', message: 'Version conflict', details: { currentVersion: 5, ifMatchVersion: 3 } } })
        }
        return { ...DRAFT, version: 6 }
      },
    })
    renderPage()
    await openFrom(user, 'stockDetail.openPoints.notBought.resume')
    fireEvent.change(textbox('stockDetail.purchase.fields.purchaseInvoiceRef'), { target: { value: 'R-78' } })

    await user.click(within(bar()).getByRole('button', { name: t('stockDetail.purchase.draft.later') }))
    expect(await screen.findByText(t('stockDetail.purchase.draft.stale'))).toBeInTheDocument()
    expect(purchase()).not.toBeNull()
    await user.click(within(bar()).getByRole('button', { name: t('stockDetail.purchase.draft.later') }))
    await waitFor(() => expect(purchase()).toBeNull())
    expect(calls.map((c) => c.ifMatch)).toEqual(['3', '5'])
    expect(calls[1].body).toMatchObject({ purchaseInvoiceRef: 'R-78', purchasePrice: '18500', additionalCosts: '450' })
  })

  it('a colleague\'s draft read meanwhile neither closes the open purchase nor replaces what was typed', async () => {
    const user = userEvent.setup()
    const { calls, colleagueSaves } = install(ITEM)
    const { queryClient } = renderPage()
    await openFrom(user, 'stockDetail.purchase.recordButton')
    fireEvent.change(textbox('stockDetail.purchase.fields.purchaseInvoiceRef'), { target: { value: 'R-90' } })

    colleagueSaves()
    await queryClient.refetchQueries({ queryKey: ['stock-item', ID], exact: true })
    // The open point (behind the purchase) now names the colleague's draft; the purchase is untouched.
    await waitFor(() => expect(queryClient.getQueryData<StockItemRead>(['stock-item', ID])?.purchaseDraft).not.toBeNull())
    expect(purchase()).not.toBeNull()
    expect(textbox('stockDetail.purchase.fields.purchaseInvoiceRef').value).toBe('R-90')
    expect(screen.queryByText(t('stockDetail.purchase.draft.started', { name: 'Peter Keller', date: '20.12.2026' }))).toBeNull()
    expect(calls).toHaveLength(0)
  })

  it('a colleague\'s draft saved while this purchase was open on none is a stale save, said, never replaced unasked', async () => {
    const user = userEvent.setup()
    const { calls, colleagueSaves } = install(ITEM)
    const { queryClient } = renderPage()
    await openFrom(user, 'stockDetail.purchase.recordButton')
    fireEvent.change(textbox('stockDetail.purchase.fields.purchaseInvoiceRef'), { target: { value: 'R-90' } })
    colleagueSaves()
    await queryClient.refetchQueries({ queryKey: ['stock-item', ID], exact: true })
    await waitFor(() => expect(queryClient.getQueryData<StockItemRead>(['stock-item', ID])?.purchaseDraft).not.toBeNull())

    await user.click(within(bar()).getByRole('button', { name: t('stockDetail.purchase.draft.later') }))
    expect(await screen.findByText(t('stockDetail.purchase.draft.stale'))).toBeInTheDocument()
    expect(purchase()).not.toBeNull()
    // Ruling vv: warned, the next press replaces the colleague's draft with these entries.
    await user.click(within(bar()).getByRole('button', { name: t('stockDetail.purchase.draft.later') }))
    await waitFor(() => expect(purchase()).toBeNull())
    expect(calls.map((c) => c.ifMatch)).toEqual(['0', '3'])
    expect(calls[1].body).toMatchObject({ purchaseInvoiceRef: 'R-90' })
  })

  it('«Entwurf verwerfen» on the open point asks first, then removes the draft', async () => {
    const user = userEvent.setup()
    const { calls } = install(WITH_DRAFT, { draft: DRAFT })
    renderPage()
    const point = await notBought()
    await user.click(await within(point).findByRole('button', { name: t('stockDetail.purchase.draft.discard') }))
    // Kept: nothing sent.
    await user.click(await screen.findByRole('button', { name: t('stockDetail.purchase.draft.keep') }))
    expect(calls).toHaveLength(0)

    await user.click(within(point).getByRole('button', { name: t('stockDetail.purchase.draft.discard') }))
    const dialog = await screen.findByRole('dialog', { name: t('stockDetail.purchase.draft.discardQuestion') })
    await user.click(within(dialog).getByRole('button', { name: t('stockDetail.purchase.draft.discard') }))
    await waitFor(() => expect(calls).toEqual([{ method: 'DELETE', body: undefined, ifMatch: '3' }]))
    // The car read again: no draft, the step is «Einkauf erfassen» again.
    expect(await within(await notBought()).findByRole('button', { name: t('stockDetail.purchase.recordButton') })).toBeInTheDocument()
  })

  it('«Entwurf verwerfen» in the resumed purchase asks first, removes the draft and closes the purchase', async () => {
    const user = userEvent.setup()
    const { calls } = install(WITH_DRAFT, { draft: DRAFT })
    renderPage()
    const region = await openFrom(user, 'stockDetail.openPoints.notBought.resume')
    await user.click(within(region).getByRole('button', { name: t('stockDetail.purchase.draft.discard') }))
    const dialog = await screen.findByRole('dialog', { name: t('stockDetail.purchase.draft.discardQuestion') })
    await user.click(within(dialog).getByRole('button', { name: t('stockDetail.purchase.draft.discard') }))

    await waitFor(() => expect(purchase()).toBeNull())
    expect(screen.queryByText(t('common.discardQuestion.title'))).toBeNull()
    expect(calls).toEqual([{ method: 'DELETE', body: undefined, ifMatch: '3' }])
  })
})
