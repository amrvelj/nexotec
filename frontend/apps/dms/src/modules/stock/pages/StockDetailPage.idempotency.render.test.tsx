// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { cleanup, fireEvent, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend, status } from '../../../test/fakeBackend'
import type { StockItemRead } from '../../../api/types'
import { StockDetailPage } from './StockDetailPage'
import { pickSupplier, supplierSearchRoute, fillTakeOver } from '../../../test/purchaseSupplier'

// KAN-266 — the stock detail page's POSTs (the purchase, a Wagenbuch cost)
// carry one Idempotency-Key per submission, and a successful write retires
// it. A cost's retry keeping its key is pinned in
// RecordCostDialog.render.test.tsx; the purchase's below (KAN-272: the
// purchase now shows a failed save instead of dropping it).

const ID = 'st-1'
const ITEM: StockItemRead = {
  id: ID, stockNumber: 'S-000002', vehicleLabel: 'VW Golf 2019', vin: null, vehicleId: null, condition: 'used', conditionChangeTargets: [],
  lifecycleStatus: 'in_stock', reservationState: 'none', bodyStyle: null, exteriorColour: null, odometerKm: null,
  firstRegistrationDate: null, basePrice: null, listPrice: null, effectivePrice: null,   notionalInputTaxApplicable: null, notionalInputTaxRate: null, notionalInputTaxAmount: null,
  notionalInputTaxOverridden: false, purchasePrice: null, purchaseDate: null, purchaseInvoiceRef: null,
  supplierContactId: null, supplierLabel: null, tradeInContactId: null, supplierIsVatRegistered: null, orderDate: null, expectedDelivery: null, inStockAt: null,
  leftStockAt: null, notForListingAt: null, notForListingBy: null, notForListingByLabel: null, pipelineRef: null, locationId: null, locationLabel: null, valuationRefId: null, valuationRefSource: null,
  valuationRefAmount: null, valuationRefValuedAt: null, isInvoiceable: true, version: 1,
  createdAt: '2026-01-01T00:00:00Z', updatedAt: '2026-01-01T00:00:00Z',
}

function install({ failFirstPurchase = false }: { failFirstPurchase?: boolean } = {}) {
  let purchaseFailed = !failFirstPurchase
  return installFakeBackend([
    supplierSearchRoute(),
    { method: 'GET', match: new RegExp(`^/inventory/stock-items/${ID}$`), handler: () => ITEM },
    { method: 'GET', match: new RegExp(`^/inventory/stock-items/${ID}/ledger-entries$`), handler: () => ({ items: [] }) },
    {
      method: 'POST',
      match: new RegExp(`^/inventory/stock-items/${ID}/ledger-entries$`),
      handler: (req) => ({ __status: 201, body: { id: 'le-1', stockItemId: ID, ...(req.body as object) } }),
    },
    {
      method: 'POST',
      match: new RegExp(`^/inventory/stock-items/${ID}/purchase$`),
      handler: (req) => {
        if (!purchaseFailed) {
          purchaseFailed = true
          return status(503, { error: { code: 'unavailable', message: 'Purchase ledger unavailable', details: null } })
        }
        return { ...ITEM, ...(req.body as object), version: 2 }
      },
    },
  ])
}

function renderTab(tab: string) {
  renderWithProviders(
    <Routes>
      <Route path="/stock/:id" element={<StockDetailPage />} />
    </Routes>,
    { route: `/stock/${ID}?tab=${tab}` },
  )
}

const keysOf = (backend: ReturnType<typeof install>, segment: string) =>
  backend.callsTo(new RegExp(`/${segment}$`), 'POST').map((call) => call.headers.get('Idempotency-Key'))

afterEach(() => cleanup())

describe('StockDetailPage — one Idempotency-Key per submission (KAN-266)', () => {
  it('two identical costs booked in a row are two submissions, each under its own key', async () => {
    const user = userEvent.setup()
    const backend = install()
    renderTab('wagenbuch')

    const book = async () => {
      await user.click(await screen.findByRole('button', { name: i18n.t('stockDetail.wagenbuch.recordButton') }))
      await user.click(await screen.findByRole('textbox', { name: i18n.t('stockDetail.wagenbuch.fields.category') }))
      await user.click((await screen.findAllByRole('option'))[0])
      await user.type(screen.getByRole('textbox', { name: i18n.t('stockDetail.wagenbuch.fields.amount') }), '350')
      await user.click(screen.getByRole('button', { name: i18n.t('stockDetail.wagenbuch.submit') }))
    }
    await book()
    await waitFor(() => expect(keysOf(backend, 'ledger-entries')).toHaveLength(1))
    await waitFor(() => expect(screen.queryByRole('region', { name: i18n.t('stockDetail.purchase.inPlace.title') })).not.toBeInTheDocument())
    await book()
    await waitFor(() => expect(keysOf(backend, 'ledger-entries')).toHaveLength(2))

    const [first, second] = keysOf(backend, 'ledger-entries')
    expect(first).toBeTruthy()
    expect(second).toBeTruthy()
    expect(second).not.toBe(first)
  })

  it('the purchase carries a key beside its If-Match', async () => {
    const user = userEvent.setup()
    const backend = install()
    renderTab('details')

    await user.click(await screen.findByText(i18n.t('stockDetail.purchase.title')))
    // The purchase card's button; the open point «Nicht eingekauft» above the tabs carries the same step (KAN-1265).
    await user.click((await screen.findAllByRole('button', { name: i18n.t('stockDetail.purchase.recordButton') })).at(-1)!)
    // KAN-1265 PR 10: the purchase opens on the car page itself, in place of the tabs.
    const purchase = await screen.findByRole('region', { name: i18n.t('stockDetail.purchase.inPlace.title') })
    // The first match: the VAT-registered checkbox's label starts with the supplier's.
    const field = (key: string) =>
      within(purchase).getAllByLabelText(i18n.t(`stockDetail.purchase.fields.${key}`), { exact: false })[0]
    await pickSupplier()
    fillTakeOver()
    await user.type(field('purchasePrice'), '18500')
    fireEvent.change(field('purchaseDate'), { target: { value: '2026-09-01' } })
    await user.click(within(purchase).getByRole('button', { name: i18n.t('stockDetail.purchase.inPlace.book') }))
    await waitFor(() => expect(backend.callsTo(/\/purchase$/, 'POST')).toHaveLength(1))

    const [call] = backend.callsTo(/\/purchase$/, 'POST')
    expect(call.headers.get('If-Match')).toBe('1')
    expect(call.headers.get('Idempotency-Key')).toBeTruthy()
  })

  it('a failed purchase is said in the UI language, keeps the purchase filled, and the retry reuses the key (KAN-272)', async () => {
    const user = userEvent.setup()
    const backend = install({ failFirstPurchase: true })
    renderTab('details')

    await user.click(await screen.findByText(i18n.t('stockDetail.purchase.title')))
    // The purchase card's button; the open point «Nicht eingekauft» above the tabs carries the same step (KAN-1265).
    await user.click((await screen.findAllByRole('button', { name: i18n.t('stockDetail.purchase.recordButton') })).at(-1)!)
    // KAN-1265 PR 10: the purchase opens on the car page itself, in place of the tabs.
    const purchase = await screen.findByRole('region', { name: i18n.t('stockDetail.purchase.inPlace.title') })
    const field = (key: string) =>
      within(purchase).getAllByLabelText<HTMLInputElement>(i18n.t(`stockDetail.purchase.fields.${key}`), { exact: false })[0]
    await pickSupplier()
    fillTakeOver()
    await user.type(field('purchasePrice'), '18500')
    fireEvent.change(field('purchaseDate'), { target: { value: '2026-09-01' } })
    const submit = within(purchase).getByRole('button', { name: i18n.t('stockDetail.purchase.inPlace.book') })
    await user.click(submit)

    expect((await within(purchase).findByRole('alert')).textContent).toBe(i18n.t('stockDetail.purchase.error'))
    expect(within(purchase).getByTestId('purchase-supplier').textContent).toContain('Hans Muster')
    await waitFor(() => expect(submit).not.toHaveAttribute('data-loading'))

    await user.click(submit)
    await waitFor(() => expect(backend.callsTo(/\/purchase$/, 'POST')).toHaveLength(2))
    await waitFor(() => expect(screen.queryByRole('region', { name: i18n.t('stockDetail.purchase.inPlace.title') })).not.toBeInTheDocument())

    const [failedKey, retryKey] = backend.callsTo(/\/purchase$/, 'POST').map((call) => call.headers.get('Idempotency-Key'))
    expect(failedKey).toBeTruthy()
    expect(retryKey).toBe(failedKey)
  })
})
