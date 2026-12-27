// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { fireEvent, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend, status, type FakeRoute } from '../../../test/fakeBackend'
import { beginningsLost, keyByKey } from '../../../test/keyByKey'
import { contact } from '../../../test/fixtures'
import type { SalesOfferRead } from '../../../api/types'
import { OfferWorkspacePage } from './OfferWorkspacePage'

// KAN-323 — adding an accessory cleared the typed form before the save had
// landed. A refused save (said on screen since KAN-314) then looked like a
// save and lost what the seller typed — ADR-035: a failed save must not
// look like a save and must not discard input.

const offerAt = (version: number, overrides: Partial<SalesOfferRead> = {}): SalesOfferRead => ({
  id: 'o1',
  offerNumber: 'ANG-2026-0323',
  status: 'draft',
  contactId: 'cust-1',
  contactLabel: 'Hans Muster',
  contactLocality: null,
  vehicleSource: 'stock',
  stockItemId: 'st-1',
  vehicleLabel: 'VW Golf 2024',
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
  discountType: null,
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
  containers: [
    { id: 'contact', requirement: 'required', status: 'complete' },
    { id: 'vehicle', requirement: 'required', status: 'complete' },
    { id: 'pricing', requirement: 'required', status: 'complete' },
    { id: 'trade_in', requirement: 'optional', status: 'not_started' },
    { id: 'leasing', requirement: 'optional', status: 'not_started' },
  ],
  vehicleCondition: 'new',
  version,
  createdAt: '2026-02-01T00:00:00Z',
  updatedAt: '2026-02-01T00:00:00Z',
  ...overrides,
})

const accessory = (id: string, label: string, unitPrice: string) => ({
  id, kind: 'accessory', code: id.toUpperCase(), label, unitPrice, quantity: 1, included: true,
  discountType: null, discountValue: null, discountResolvedAmount: null, discountSuppressedReason: null, position: 1,
})

function installBackend(routes: FakeRoute[]) {
  return installFakeBackend([
    ...routes,
    { method: 'GET', match: /^\/sales\/offers\/o1$/, handler: () => offerAt(1) },
    { match: /^\/integrations\/capabilities\/packages$/, handler: () => ({ capabilityCode: 'packages', granted: true }) },
    { method: 'GET', match: /^\/sales\/offers\/o1\/line-items$/, handler: () => ({ items: [] }) },
    { match: /^\/contacts\/cust-1$/, handler: () => contact({ id: 'cust-1', firstName: 'Hans', lastName: 'Muster' }) },
  ])
}

function renderWorkspace() {
  return renderWithProviders(
    <Routes>
      <Route path="/sales/offers/:id" element={<OfferWorkspacePage />} />
    </Routes>,
    { route: '/sales/offers/o1' },
  )
}

async function typeAccessory(user: ReturnType<typeof userEvent.setup>) {
  const label = await screen.findByLabelText(i18n.t('offerWorkspace.lineItems.accessoryLabel'))
  await user.type(label, 'Fussmatten')
  await user.type(screen.getByLabelText(i18n.t('offerWorkspace.lineItems.accessoryPrice')), '120')
  await user.type(screen.getByLabelText(i18n.t('offerWorkspace.lineItems.accessoryDiscount')), '10')
  await user.click(screen.getByRole('button', { name: i18n.t('offerWorkspace.lineItems.add') }))
}

describe('OfferWorkspace — the accessory form keeps its values until the save lands (KAN-323)', () => {
  it('a refused save says so and leaves the typed accessory in the form', async () => {
    const user = userEvent.setup()
    const backend = installBackend([
      {
        method: 'PUT',
        match: /^\/sales\/offers\/o1\/line-items$/,
        handler: () =>
          status(409, {
            error: {
              code: 'conflict',
              message: 'SalesOffer has been modified since If-Match version 1 (current version is 2).',
              details: { currentVersion: 2, ifMatchVersion: 1 },
            },
          }),
      },
    ])
    renderWorkspace()

    await typeAccessory(user)
    await waitFor(() => expect(backend.callsTo(/\/line-items$/, 'PUT')).toHaveLength(1))
    expect(await screen.findByText(i18n.t('offerWorkspace.errors.saveRefused.staleVersion'))).toBeInTheDocument()

    expect(screen.getByLabelText(i18n.t('offerWorkspace.lineItems.accessoryLabel'))).toHaveValue('Fussmatten')
    expect(screen.getByLabelText(i18n.t('offerWorkspace.lineItems.accessoryPrice'))).toHaveValue("CHF 120.00") // KAN-168: CHF inputs read CHF 12'500.00
    expect(screen.getByLabelText(i18n.t('offerWorkspace.lineItems.accessoryDiscount'))).toHaveValue('CHF 10.00')
    expect(screen.getByRole('button', { name: i18n.t('offerWorkspace.lineItems.add') })).toBeEnabled()
  })

  it('a save that lands clears the form', async () => {
    const user = userEvent.setup()
    let serverLines: ReturnType<typeof accessory>[] = []
    const backend = installBackend([
      {
        method: 'PUT',
        match: /^\/sales\/offers\/o1\/line-items$/,
        handler: (req) => {
          const sent = (req.body as { accessories: Array<{ label: string; unitPrice: string }> }).accessories
          serverLines = sent.map((a, i) => accessory(`a${i + 1}`, a.label, a.unitPrice))
          return offerAt(2, { accessoriesTotal: '120.00', grossPrice: '30120.00' })
        },
      },
      { method: 'GET', match: /^\/sales\/offers\/o1\/line-items$/, handler: () => ({ items: serverLines }) },
    ])
    renderWorkspace()

    await typeAccessory(user)
    await waitFor(() => expect(backend.callsTo(/\/line-items$/, 'PUT')).toHaveLength(1))
    expect((backend.callsTo(/\/line-items$/, 'PUT')[0].body as { accessories: unknown[] }).accessories).toEqual([
      expect.objectContaining({ label: 'Fussmatten', unitPrice: '120', discountType: 'amount', discountValue: '10' }),
    ])

    expect(await screen.findByText('Fussmatten')).toBeInTheDocument()
    await waitFor(() => expect(screen.getByLabelText(i18n.t('offerWorkspace.lineItems.accessoryLabel'))).toHaveValue(''))
    expect(screen.getByLabelText(i18n.t('offerWorkspace.lineItems.accessoryPrice'))).toHaveValue('')
    expect(screen.getByLabelText(i18n.t('offerWorkspace.lineItems.accessoryDiscount'))).toHaveValue('')
    expect(screen.queryByText(i18n.t('offerWorkspace.errors.saveRefused.staleVersion'))).not.toBeInTheDocument()
  })
})

describe('OfferWorkspace — «Hinzufügen» says what the accessory still needs (KAN-873)', () => {
  it('without a label or a price the button stays live, says what is missing and sends nothing', async () => {
    const user = userEvent.setup()
    const backend = installBackend([
      { method: 'PUT', match: /^\/sales\/offers\/o1\/line-items$/, handler: () => ({ items: [accessory('a1', 'Fussmatten', '120.00')] }) },
    ])
    renderWorkspace()

    const add = await screen.findByRole('button', { name: i18n.t('offerWorkspace.lineItems.add') })
    // The UI/UX Specification (Forms): disabled only while a request is in flight.
    expect(add).toBeEnabled()
    await user.click(add)
    expect(await screen.findByText(i18n.t('offerWorkspace.lineItems.accessoryLabelMissing'))).toBeInTheDocument()
    expect(screen.getByText(i18n.t('offerWorkspace.lineItems.accessoryPriceMissing'))).toBeInTheDocument()
    expect(backend.callsTo(/\/line-items$/, 'PUT')).toHaveLength(0)

    // A label alone still lacks the price.
    await user.type(screen.getByLabelText(i18n.t('offerWorkspace.lineItems.accessoryLabel')), 'Fussmatten')
    expect(screen.queryByText(i18n.t('offerWorkspace.lineItems.accessoryLabelMissing'))).toBeNull()
    await user.click(add)
    expect(screen.getByText(i18n.t('offerWorkspace.lineItems.accessoryPriceMissing'))).toBeInTheDocument()
    expect(backend.callsTo(/\/line-items$/, 'PUT')).toHaveLength(0)

    await user.type(screen.getByLabelText(i18n.t('offerWorkspace.lineItems.accessoryPrice')), '120')
    await user.click(add)
    await waitFor(() => expect(backend.callsTo(/\/line-items$/, 'PUT')).toHaveLength(1))
  })
})

describe('OfferWorkspace — an accessory discount is at most its line (KAN-1328)', () => {
  it.each([
    ['300.01', () => i18n.t('common.notAbove', { limit: 'CHF 300.00' })],
    ['-5', () => i18n.t('common.notNegative')],
  ])('%s says why beside the field and sends nothing; the line\'s own price goes', async (typed, sentence) => {
    const user = userEvent.setup()
    const backend = installBackend([
      { method: 'PUT', match: /^\/sales\/offers\/o1\/line-items$/, handler: () => offerAt(2) },
    ])
    renderWorkspace()

    await user.type(await screen.findByLabelText(i18n.t('offerWorkspace.lineItems.accessoryLabel')), 'Fussmatten')
    fireEvent.change(screen.getByLabelText(i18n.t('offerWorkspace.lineItems.accessoryPrice')), { target: { value: '150' } })
    fireEvent.change(screen.getByLabelText(i18n.t('offerWorkspace.lineItems.accessoryQuantity')), { target: { value: '2' } })
    const discount = screen.getByLabelText(i18n.t('offerWorkspace.lineItems.accessoryDiscount'))
    fireEvent.change(discount, { target: { value: typed } })
    await user.click(screen.getByRole('button', { name: i18n.t('offerWorkspace.lineItems.add') }))

    expect(await screen.findByText(sentence())).toBeInTheDocument()
    expect(backend.callsTo(/\/line-items$/, 'PUT')).toHaveLength(0)

    fireEvent.change(discount, { target: { value: '300' } })
    await user.click(screen.getByRole('button', { name: i18n.t('offerWorkspace.lineItems.add') }))
    await waitFor(() => expect(backend.callsTo(/\/line-items$/, 'PUT')).toHaveLength(1))
  })
})

describe('OfferWorkspace — a negative price or a quantity below 1 is refused in the field (KAN-1620)', () => {
  it('says why beside the field and sends nothing until both are fixed', async () => {
    const user = userEvent.setup()
    const backend = installBackend([
      { method: 'PUT', match: /^\/sales\/offers\/o1\/line-items$/, handler: () => ({ items: [accessory('a1', 'Fussmatten', '120.00')] }) },
    ])
    renderWorkspace()

    await user.type(await screen.findByLabelText(i18n.t('offerWorkspace.lineItems.accessoryLabel')), 'Fussmatten')
    await user.type(screen.getByLabelText(i18n.t('offerWorkspace.lineItems.accessoryPrice')), '-5000')
    const quantity = screen.getByLabelText(i18n.t('offerWorkspace.lineItems.accessoryQuantity'))
    await user.clear(quantity)
    await user.type(quantity, '0')
    const add = screen.getByRole('button', { name: i18n.t('offerWorkspace.lineItems.add') })
    await user.click(add)

    expect(await screen.findByText(i18n.t('offerWorkspace.lineItems.accessoryPriceNegative'))).toBeInTheDocument()
    expect(screen.getByText(i18n.t('offerWorkspace.lineItems.accessoryQuantityInvalid'))).toBeInTheDocument()
    expect(backend.callsTo(/\/line-items$/, 'PUT')).toHaveLength(0)

    // A discount beside the refused price is not measured against it (no «höchstens CHF -5'000.00»).
    const discount = screen.getByLabelText(i18n.t('offerWorkspace.lineItems.accessoryDiscount'))
    fireEvent.change(discount, { target: { value: '10' } })
    await user.click(add)
    expect(screen.getByText(i18n.t('offerWorkspace.lineItems.accessoryPriceNegative'))).toBeInTheDocument()
    expect(discount).not.toHaveAttribute('aria-invalid', 'true')
    fireEvent.change(discount, { target: { value: '' } })

    const price = screen.getByLabelText(i18n.t('offerWorkspace.lineItems.accessoryPrice'))
    await user.clear(price)
    await user.type(price, '120')
    await user.clear(quantity)
    await user.type(quantity, '2')
    await user.click(add)
    await waitFor(() => expect(backend.callsTo(/\/line-items$/, 'PUT')).toHaveLength(1))
    expect((backend.callsTo(/\/line-items$/, 'PUT')[0].body as { accessories: unknown[] }).accessories).toEqual([
      expect.objectContaining({ unitPrice: '120', quantity: 2 }),
    ])
  })
})

describe('OfferWorkspace — the accessory line keeps a figure while it is typed (KAN-1652)', () => {
  it('price, quantity and discount key by key; a lone «-» is no figure: said at the field, nothing sent, no NaN', async () => {
    const user = userEvent.setup()
    const backend = installBackend([{ method: 'PUT', match: /^\/sales\/offers\/o1\/line-items$/, handler: () => offerAt(2) }])
    renderWorkspace()
    await user.type(await screen.findByLabelText(i18n.t('offerWorkspace.lineItems.accessoryLabel')), 'Fussmatten')
    const price = screen.getByLabelText(i18n.t('offerWorkspace.lineItems.accessoryPrice'))
    const quantity = screen.getByLabelText(i18n.t('offerWorkspace.lineItems.accessoryQuantity'))
    const discount = screen.getByLabelText(i18n.t('offerWorkspace.lineItems.accessoryDiscount'))
    const add = screen.getByRole('button', { name: i18n.t('offerWorkspace.lineItems.add') })
    expect(await beginningsLost(user, price, { prefix: 'CHF ' })).toEqual([])
    await user.click(add)
    expect(await screen.findByText(i18n.t('offerWorkspace.lineItems.accessoryPriceMissing'))).toBeInTheDocument()
    await keyByKey(user, price, '150')

    // Left empty the quantity is one and the discount none; a «-» is neither, so it is refused.
    for (const field of [quantity, discount]) {
      expect(await beginningsLost(user, field, field === discount ? { prefix: 'CHF ' } : {})).toEqual([])
      await user.click(add)
      expect(await screen.findByText(i18n.t('common.notYetANumber'))).toBeInTheDocument()
      await waitFor(() => expect(field).toHaveValue('-'))
      expect(document.body).not.toHaveTextContent('NaN')
      expect(backend.callsTo(/\/line-items$/, 'PUT')).toHaveLength(0)
      await keyByKey(user, field, field === discount ? '0,5' : '2')
    }
    await user.click(add)
    await waitFor(() => expect(backend.callsTo(/\/line-items$/, 'PUT')).toHaveLength(1))
    expect((backend.callsTo(/\/line-items$/, 'PUT')[0].body as { accessories: unknown[] }).accessories).toEqual([
      expect.objectContaining({ unitPrice: '150', quantity: 2, discountValue: '0.5' }),
    ])
  })
})
