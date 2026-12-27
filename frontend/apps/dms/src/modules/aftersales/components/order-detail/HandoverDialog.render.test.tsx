// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../../i18n'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { ALL_ENTITLEMENTS, ALL_GATED_CAPABILITIES, installFakeBackend, status, type FakeRoute } from '../../../../test/fakeBackend'
import { beginningsLost, keyByKey } from '../../../../test/keyByKey'
import type { BillingRead, ServiceOrderRead, StayPaymentRead, StayRead } from '../../../../api/types'
import { ServiceOrderDetailPage } from '../../pages/ServiceOrderDetailPage'
import { buildServiceOrderRowMenu } from '../serviceOrderRowMenu'
import { HISTORY, ORDER_ID, order } from '../../test/serviceOrderFixtures'
import { orderHeader } from '../../test/orderPage'

// KAN-817 (AS1-14): D12 «Fahrzeug übergeben» — who takes the car, the key, the mileage, the
// Kreditsperre's tick «Zahlung erhalten» (check 38), sent under If-Match; the refusals of the one
// gate said in one sentence (check 39); a cancelled order whose car is still here carries
// «Storniert: Fahrzeug steht noch bei uns» and «Fahrzeug geht: festhalten» (check 41); the
// reception tab shows the departure as stored.

const t = (key: string, options?: Record<string, unknown>) => i18n.t(key, options)
const ORDER_PATH = new RegExp(`^/service-orders/${ORDER_ID}$`)

const me: FakeRoute = {
  method: 'GET',
  match: /\/auth\/me$/,
  handler: () => ({
    user: {
      id: 'user-1', dealershipId: 'dealership-1', firstName: 'Sandra', lastName: 'Keller', email: 'sk@example.ch', phone: null,
      role: 'service_advisor', accessRoles: ['aftersales'], isDealerManager: false, employmentStatus: 'active',
      authIdentityId: 'auth-1', status: 'active', version: 1, createdAt: '2026-01-01T00:00:00Z', updatedAt: '2026-01-01T00:00:00Z',
    },
    activeDealership: { id: 'dealership-1', legalName: 'Garage Muster AG', status: 'active' },
    memberships: [{ id: 'dealership-1', legalName: 'Garage Muster AG' }],
    entitlements: ALL_ENTITLEMENTS,
    writableCapabilities: ALL_GATED_CAPABILITIES,
  }),
}

const STAY: StayRead = {
  id: 'stay-1',
  arrivedAt: '2026-11-27T07:30:00Z',
  arrivedBy: 'user-1',
  arrivedByLabel: 'Sandra Keller',
  arrivalChannel: 'desk',
  arrivalMileage: 63100,
  previousMileage: 63000,
  mileageBelowPrevious: false,
  keyTag: 'Schlüssel 03',
  parkingPlace: null,
  remark: null,
  departedAt: null,
  orders: [
    { id: ORDER_ID, orderNumber: 'WA-2026-0407', state: 'ready_for_billing' },
    { id: 'order-2', orderNumber: 'WA-2026-0408', state: 'ready_for_billing' },
  ],
  handoverNeedsPayment: false,
}

const BILLING = {
  orderId: ORDER_ID,
  version: 3,
  readyForBilling: true,
  stops: [],
  warnings: [],
  times: [],
  stepMinutes: null,
  totals: null,
  costCeiling: null,
  paymentTerms: { code: 'on_delivery', days: null, source: 'credit_block', locked: true, contactCode: null, orderCode: null },
  package: {
    packageId: 'pkg-1', payer: 'customer', madeAt: '2026-11-27T09:05:00Z', madeBy: 'user-1',
    invoiceRecipientContactId: 'contact-1', invoiceRecipientLabel: 'Nicola Croci', lines: [], vatLines: [],
    net: '511.91', vat: '41.47', total: '553.38', rounding: '-0.03', roundedTotal: '553.35',
    paymentTerms: 'on_delivery', paymentTermsDays: null, paymentTermsSource: 'credit_block',
  },
} as unknown as BillingRead

function ready(overrides: Partial<ServiceOrderRead> = {}): ServiceOrderRead {
  return order({
    state: 'ready_for_billing',
    workshopStatus: 'ready_for_pickup',
    readyForBillingAt: '2026-11-27T09:05:00Z',
    vehicleMileage: 63160,
    stay: STAY,
    ...overrides,
  })
}

function install(current: ServiceOrderRead, extra: FakeRoute[] = []) {
  return installFakeBackend([
    ...extra,
    me,
    { method: 'GET', match: ORDER_PATH, handler: () => current },
    { method: 'GET', match: /\/billing$/, handler: () => BILLING },
    { method: 'GET', match: /\/history$/, handler: () => HISTORY },
  ])
}

function renderPage(search = '') {
  renderWithProviders(
    <Routes>
      <Route path="/aftersales/orders/:id" element={<ServiceOrderDetailPage />} />
    </Routes>,
    { route: `/aftersales/orders/${ORDER_ID}${search}` },
  )
}

describe('D12 «Fahrzeug übergeben» (KAN-817)', () => {
  it('asks who takes the car, the key and the mileage, and sends the handover under If-Match', async () => {
    const left = ready({ workshopStatus: 'handed_over', stay: { ...STAY, departedAt: '2026-11-27T10:00:00Z' } })
    const backend = install(ready(), [{ method: 'POST', match: /\/handover$/, handler: () => left }])
    const user = userEvent.setup()
    renderPage()

    await user.click(await screen.findByRole('button', { name: t('serviceOrder.handover.title') }))
    const dialog = await screen.findByRole('dialog')
    expect(await within(dialog).findByTestId('handover-package')).toHaveTextContent("CHF 553.35")
    expect(within(dialog).getByTestId('handover-package')).toHaveTextContent(t('serviceOrderBilling.terms.codes.on_delivery'))
    // Check 40: the other order of the stay leaves with the car.
    expect(within(dialog).getByTestId('handover-also-leaving')).toHaveTextContent('WA-2026-0408')
    expect(within(dialog).getByTestId('handover-last-mileage')).toHaveTextContent("63'160 km")
    expect(within(dialog).queryByTestId('handover-credit-block')).toBeNull()

    // Nothing is sent without the mileage; the field says so.
    await user.click(within(dialog).getByRole('button', { name: t('serviceOrder.handover.submit') }))
    expect(await within(dialog).findByText(t('serviceOrder.handover.mileageMissing'))).toBeInTheDocument()
    expect(backend.calls.some((c) => c.method === 'POST')).toBe(false)

    await user.click(within(dialog).getByRole('radio', { name: t('serviceOrder.handover.other') }))
    await user.type(within(dialog).getByRole('textbox', { name: (n) => n.startsWith(t('serviceOrder.handover.otherName')) }), 'Lisa Fahrer')
    await user.click(within(dialog).getByRole('checkbox', { name: t('serviceOrder.handover.keyWithTag', { tag: 'Schlüssel 03' }) }))
    await user.type(within(dialog).getByRole('textbox', { name: (n) => n.startsWith(t('serviceOrder.handover.mileage')) }), '63100')
    // KAN-950 (Anto, 2026-12-03): a lower mileage warns, naming the last known reading, and is
    // sent only once confirmed — no reason asked.
    expect(within(dialog).getByTestId('mileage-below-last')).toHaveTextContent(t('common.mileage.belowLast', { last: "63'160 km" }))
    await user.click(within(dialog).getByRole('button', { name: t('serviceOrder.handover.submit') }))
    expect(await within(dialog).findByText(t('common.mileage.confirmMissing'))).toBeInTheDocument()
    expect(backend.callsTo(/\/handover$/, 'POST')).toHaveLength(0)
    await user.click(within(dialog).getByRole('checkbox', { name: t('common.mileage.confirmLower', { km: "63'100 km" }) }))
    await user.click(within(dialog).getByRole('button', { name: t('serviceOrder.handover.submit') }))

    await waitFor(() => expect(backend.callsTo(/\/handover$/, 'POST')).toHaveLength(1))
    const call = backend.callsTo(/\/handover$/, 'POST')[0]
    expect(call.body).toEqual({ takenBy: 'other', takenByName: 'Lisa Fahrer', keyHandedOver: true, mileage: 63100 })
    expect(call.headers.get('If-Match')).toBe('3')
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
  })

  it("the last reading is this stay's arrival when the vehicle has none yet (KAN-1232)", async () => {
    // Received at 42'180 km; the arrival reaches the vehicle only by event, so `vehicleMileage` is
    // still empty. The server hands the handover's own last reading on the stay.
    install(ready({ vehicleMileage: null, stay: { ...STAY, arrivalMileage: 42180, handoverPreviousMileage: 42180 } }))
    const user = userEvent.setup()
    renderPage()

    await user.click(await screen.findByRole('button', { name: t('serviceOrder.handover.title') }))
    const dialog = await screen.findByRole('dialog')
    expect(await within(dialog).findByTestId('handover-last-mileage')).toHaveTextContent(t('serviceOrder.handover.lastMileage', { km: "42'180" }))
    await user.type(within(dialog).getByRole('textbox', { name: (n) => n.startsWith(t('serviceOrder.handover.mileage')) }), '42000')
    expect(within(dialog).getByTestId('mileage-below-last')).toHaveTextContent(t('common.mileage.belowLast', { last: "42'180 km" }))
  })

  it('a minus sign is refused at the field, never stripped, and nothing is sent (KAN-950)', async () => {
    const backend = install(ready(), [{ method: 'POST', match: /\/handover$/, handler: () => ready() }])
    const user = userEvent.setup()
    renderPage('?dialog=handover')
    const dialog = await screen.findByRole('dialog')
    await user.click(within(dialog).getByRole('checkbox', { name: t('serviceOrder.handover.keyWithTag', { tag: 'Schlüssel 03' }) }))
    const field = within(dialog).getByRole('textbox', { name: (n) => n.startsWith(t('serviceOrder.handover.mileage')) })
    await user.type(field, '-5')
    expect(field).toHaveValue('-5')
    expect(within(dialog).getByText(t('common.mileage.invalid'))).toBeInTheDocument()
    await user.click(within(dialog).getByRole('button', { name: t('serviceOrder.handover.submit') }))
    expect(field).toHaveValue('-5')
    expect(backend.callsTo(/\/handover$/, 'POST')).toHaveLength(0)

    await user.clear(field)
    await user.type(field, '63200')
    expect(within(dialog).queryByTestId('mileage-below-last')).toBeNull()
    await user.click(within(dialog).getByRole('button', { name: t('serviceOrder.handover.submit') }))
    await waitFor(() => expect(backend.callsTo(/\/handover$/, 'POST')).toHaveLength(1))
    expect(backend.callsTo(/\/handover$/, 'POST')[0].body).toMatchObject({ mileage: 63200 })
  })

  it('an unticked key or payment is said beside its tick, and nothing is sent (KAN-847)', async () => {
    const backend = install(ready({ stay: { ...STAY, handoverNeedsPayment: true } }))
    const user = userEvent.setup()
    renderPage('?dialog=handover')
    const dialog = await screen.findByRole('dialog')
    await user.type(within(dialog).getByRole('textbox', { name: (n) => n.startsWith(t('serviceOrder.handover.mileage')) }), '63200')
    await user.click(within(dialog).getByRole('button', { name: t('serviceOrder.handover.submit') }))
    expect(await within(dialog).findByText(t('serviceOrder.handover.keyMissing'))).toBeInTheDocument()
    expect(within(dialog).getByText(t('serviceOrder.handover.paymentMissing'))).toBeInTheDocument()
    expect(backend.callsTo(/\/handover$/, 'POST')).toHaveLength(0)
  })

  it('with a Kreditsperre the dialog records the amount and how it was paid (check 38, check 52; KAN-1005)', async () => {
    const backend = install(ready({ stay: { ...STAY, handoverNeedsPayment: true } }), [
      { method: 'POST', match: /\/handover$/, handler: () => ready() },
    ])
    const user = userEvent.setup()
    renderPage('?dialog=handover')
    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByTestId('handover-credit-block')).toHaveTextContent(t('serviceOrder.handover.creditBlock'))
    expect(within(dialog).queryByRole('checkbox', { name: 'Zahlung erhalten' })).toBeNull()
    // KAN-1652: typed key by key; a lone «-» is no amount.
    const received = within(dialog).getByRole('textbox', { name: (n) => n.startsWith(t('serviceOrder.payment.amount')) })
    expect(await beginningsLost(user, received, { prefix: 'CHF ' })).toEqual([])
    await user.click(within(dialog).getByRole('button', { name: t('serviceOrder.handover.submit') }))
    expect(await within(dialog).findByText(t('serviceOrder.handover.paymentMissing'))).toBeInTheDocument()
    expect(backend.callsTo(/\/handover$/, 'POST')).toHaveLength(0)
    await keyByKey(user, received, '129.25')
    await user.click(within(dialog).getByText(t('serviceOrder.payment.methods.twint')))
    await user.click(within(dialog).getByRole('checkbox', { name: t('serviceOrder.handover.keyWithTag', { tag: 'Schlüssel 03' }) }))
    await user.type(within(dialog).getByRole('textbox', { name: (n) => n.startsWith(t('serviceOrder.handover.mileage')) }), '63200')
    await user.click(within(dialog).getByRole('button', { name: t('serviceOrder.handover.submit') }))
    await waitFor(() => expect(backend.callsTo(/\/handover$/, 'POST')).toHaveLength(1))
    expect(backend.callsTo(/\/handover$/, 'POST')[0].body).toMatchObject({
      takenBy: 'contact',
      payment: { amount: '129.25', method: 'twint' },
    })
  })

  it('with a Kreditsperre and two orders leaving, D12 shows the total over both and names them (KAN-1073)', async () => {
    install(ready({ stay: { ...STAY, handoverNeedsPayment: true, handoverTotal: '1012.70' } }))
    renderPage('?dialog=handover')
    const dialog = await screen.findByRole('dialog')
    const all = await within(dialog).findByTestId('handover-total-all-orders')
    expect(all).toHaveTextContent(t('serviceOrder.handover.totalAllOrders', { orders: 'WA-2026-0407, WA-2026-0408' }))
    expect(all).toHaveTextContent("CHF 1'012.70")
    // The opened order's own package stays as it was.
    expect(within(dialog).getByTestId('handover-package')).toHaveTextContent('CHF 553.35')
  })

  it('without a Kreditsperre, or with one order alone, no total over all orders is shown (KAN-1073)', async () => {
    install(ready({ stay: { ...STAY, handoverNeedsPayment: false, handoverTotal: null } }))
    renderPage('?dialog=handover')
    const dialog = await screen.findByRole('dialog')
    await within(dialog).findByTestId('handover-package')
    expect(within(dialog).queryByTestId('handover-total-all-orders')).toBeNull()
  })

  it('a Kreditsperre with the opened order alone shows its own total only (KAN-1073)', async () => {
    install(ready({ stay: { ...STAY, handoverNeedsPayment: true, handoverTotal: '553.35', orders: [STAY.orders[0]] } }))
    renderPage('?dialog=handover')
    const dialog = await screen.findByRole('dialog')
    await within(dialog).findByTestId('handover-package')
    expect(within(dialog).queryByTestId('handover-total-all-orders')).toBeNull()
  })

  it('the reception tab shows the payment record and corrects an entry with a reason (KAN-1005)', async () => {
    const first: StayPaymentRead = {
      id: 'pay-1', amount: '120.00', method: 'cash', takenBy: 'user-1', takenByLabel: 'Sandra Keller',
      takenAt: '2026-11-27T10:00:00Z', correctsPaymentId: null, correctionReason: null, correctedById: null,
    }
    const departed = (payments: StayPaymentRead[]) =>
      ready({
        workshopStatus: 'handed_over',
        stay: {
          ...STAY, departedAt: '2026-11-27T10:00:00Z', departureKind: 'handover', departedBy: 'user-1',
          departedByLabel: 'Sandra Keller', takenByKind: 'contact', takenByName: 'Nicola Croci', keyHandedOver: true,
          departureMileage: 63100, paymentReceived: true, payments, paymentAmountUnknown: false,
        },
      })
    const second: StayPaymentRead = {
      ...first, id: 'pay-2', amount: '129.25', method: 'card', correctsPaymentId: 'pay-1',
      correctionReason: 'Falscher Betrag getippt',
    }
    const backend = install(departed([first]), [
      {
        method: 'POST',
        match: /\/handover-payments\/pay-1\/corrections$/,
        handler: () => departed([{ ...first, correctedById: 'pay-2' }, second]),
      },
    ])
    const user = userEvent.setup()
    renderPage('?tab=reception')
    const payment = await screen.findByTestId('departure-payment')
    expect(within(payment).getByTestId('payment-pay-1')).toHaveTextContent("CHF 120.00 · Bar")
    expect(within(payment).getByTestId('payment-pay-1')).toHaveTextContent('Sandra Keller')

    await user.click(within(payment).getByTestId('payment-correct'))
    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByTestId('payment-correct-was')).toHaveTextContent('CHF 120.00')
    // Nothing is sent without a reason; the field says so.
    await user.click(within(dialog).getByRole('button', { name: t('serviceOrder.payment.correctSubmit') }))
    expect(await within(dialog).findByText(t('serviceOrder.payment.reasonMissing'))).toBeInTheDocument()
    expect(backend.callsTo(/\/corrections$/, 'POST')).toHaveLength(0)

    const amount = within(dialog).getByRole('textbox', { name: (n) => n.startsWith(t('serviceOrder.payment.amount')) })
    expect(await beginningsLost(user, amount, { prefix: 'CHF ' })).toEqual([])
    await user.click(within(dialog).getByRole('button', { name: t('serviceOrder.payment.correctSubmit') }))
    expect(backend.callsTo(/\/corrections$/, 'POST')).toHaveLength(0)
    await keyByKey(user, amount, '129,25')
    await user.click(within(dialog).getByText(t('serviceOrder.payment.methods.card')))
    await user.type(within(dialog).getByRole('textbox', { name: (n) => n.startsWith(t('serviceOrder.payment.reason')) }), 'Falscher Betrag getippt')
    await user.click(within(dialog).getByRole('button', { name: t('serviceOrder.payment.correctSubmit') }))
    await waitFor(() => expect(backend.callsTo(/\/corrections$/, 'POST')).toHaveLength(1))
    const call = backend.callsTo(/\/corrections$/, 'POST')[0]
    expect(call.body).toEqual({ amount: '129.25', method: 'card', reason: 'Falscher Betrag getippt' })
    expect(call.headers.get('If-Match')).toBe('3')
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    const after = await screen.findByTestId('departure-payment')
    expect(within(after).getByTestId('payment-pay-1')).toHaveTextContent(t('serviceOrder.payment.corrected'))
    expect(within(after).getByTestId('payment-pay-2')).toHaveTextContent('Falscher Betrag getippt')
  })

  it('a handover ticked before KAN-1005 reads «amount not known»', async () => {
    install(
      ready({
        workshopStatus: 'handed_over',
        stay: {
          ...STAY, departedAt: '2026-11-27T10:00:00Z', departureKind: 'handover', paymentReceived: true,
          payments: [], paymentAmountUnknown: true,
        },
      }),
    )
    renderPage('?tab=reception')
    const payment = await screen.findByTestId('departure-payment')
    expect(within(payment).getByTestId('payment-amount-unknown')).toHaveTextContent(t('serviceOrder.payment.amountUnknown'))
    expect(within(payment).queryByTestId('payment-correct')).toBeNull()
  })

  it("the gate's refusal is said in one sentence, naming the order that is not ready (check 39)", async () => {
    install(ready(), [
      {
        method: 'POST',
        match: /\/handover$/,
        handler: () =>
          status(409, {
            error: { code: 'conflict', message: 'x', details: { reason: 'service_stay_order_not_ready_for_billing', orderNumbers: ['WA-2026-0408'] } },
          }),
      },
    ])
    const user = userEvent.setup()
    renderPage('?dialog=handover')
    const dialog = await screen.findByRole('dialog')
    await user.click(within(dialog).getByRole('checkbox', { name: t('serviceOrder.handover.keyWithTag', { tag: 'Schlüssel 03' }) }))
    await user.type(within(dialog).getByRole('textbox', { name: (n) => n.startsWith(t('serviceOrder.handover.mileage')) }), '63200')
    await user.click(within(dialog).getByRole('button', { name: t('serviceOrder.handover.submit') }))
    expect(
      await within(dialog).findByText(t('apiRefusal.reasons.service_stay_order_not_ready_for_billing', { orderNumbers: 'WA-2026-0408' })),
    ).toBeInTheDocument()
  })

  it('KAN-1333, KAN-1266: an order whose car left offers no handover in the header, not even greyed, and nothing else, nor by its address', async () => {
    install(ready({ workshopStatus: 'handed_over', stay: { ...STAY, departedAt: '2026-11-27T10:00:00Z' } }))
    renderPage('?dialog=handover')
    const buttons = (await orderHeader()).getAllByRole('button')
    expect(buttons.map((button) => button.getAttribute('aria-label'))).toEqual([t('common.moreActions')])
    expect(screen.queryByRole('button', { name: t('serviceOrder.handover.title') })).toBeNull()
    expect(screen.queryByRole('dialog')).toBeNull()
  })

  it('a company as the order\'s contact is never offered as who takes the car; the driver is chosen first (criterion 3)', async () => {
    install(
      ready({
        driver: { contactId: 'driver-1', label: 'Lisa Fahrer' },
        stay: { ...STAY, contactIsBusiness: true, driverIsBusiness: false },
      }),
    )
    renderPage('?dialog=handover')
    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).queryByRole('radio', { name: t('serviceOrder.handover.contact', { name: order().contact.label }) })).toBeNull()
    expect(within(dialog).getByRole('radio', { name: t('serviceOrder.handover.driver', { name: 'Lisa Fahrer' }) })).toBeChecked()
  })

  it('the row menu disables the handover with its reason until the order is ready for billing', () => {
    const menu = buildServiceOrderRowMenu(t, { state: 'accepted', workshopStatus: 'work_done', hasAnswerableJob: true }, { onHandOver: () => undefined })
    const item = menu.edit!.find((entry) => entry.label === t('serviceOrder.handover.title'))!
    expect(item.disabled).toBe(true)
    expect(item.disabledReason).toBe(t('serviceOrder.handover.notReady'))
    const readyMenu = buildServiceOrderRowMenu(t, { state: 'ready_for_billing', workshopStatus: 'ready_for_pickup', hasAnswerableJob: true }, { onHandOver: () => undefined })
    expect(readyMenu.edit!.find((entry) => entry.label === t('serviceOrder.handover.title'))!.disabled).toBe(false)
  })

  it('the history names the handover and «festhalten» (KAN-817)', async () => {
    install(ready(), [
      {
        method: 'GET',
        match: /\/history$/,
        handler: () => ({
          items: ['service_order_handed_over', 'service_order_car_left'].map((action, index) => ({
            id: `h-${index}`, action, actorId: 'user-1', actorLabel: 'Sandra Keller', before: null,
            after: { stayId: 'stay-1' }, reason: null, createdAt: '2026-11-27T10:00:00Z',
          })),
        }),
      },
    ])
    renderPage('?tab=history')
    const entries = await screen.findAllByTestId('history-entry')
    expect(entries).toHaveLength(2)
    expect(entries.map((entry) => entry.textContent).join(' | ')).toContain(t('serviceOrder.history.actions.service_order_handed_over'))
    expect(entries.map((entry) => entry.textContent).join(' | ')).toContain(t('serviceOrder.history.actions.service_order_car_left'))
    expect(entries.some((entry) => entry.textContent?.includes(t('serviceOrder.history.otherAction')))).toBe(false)
  })

  it('the reception tab shows the departure as stored', async () => {
    install(
      ready({
        workshopStatus: 'handed_over',
        stay: {
          ...STAY,
          departedAt: '2026-11-27T10:00:00Z',
          departureKind: 'handover',
          departedBy: 'user-1',
          departedByLabel: 'Sandra Keller',
          takenByKind: 'contact',
          takenByName: 'Nicola Croci',
          keyHandedOver: true,
          departureMileage: 63100,
          departurePreviousMileage: 63160,
          departureMileageBelowPrevious: true,
          paymentReceived: null,
        },
      }),
    )
    renderPage('?tab=reception')
    const reception = await screen.findByTestId('reception')
    expect(within(reception).getByTestId('departure-left')).toHaveTextContent(`Sandra Keller · ${t('serviceOrder.departure.kind.handover')}`)
    expect(within(reception).getByTestId('departure-taken-by')).toHaveTextContent(
      `Nicola Croci · ${t('serviceOrder.departure.takerKind.contact')}`,
    )
    expect(within(reception).getByTestId('departure-mileage')).toHaveTextContent("63'100 km")
    expect(within(reception).getByTestId('departure-mileage')).toHaveTextContent(t('serviceOrder.reception.belowPrevious', { km: "63'160" }))
  })
})

describe('«Fahrzeug geht: festhalten» (KAN-817, check 41)', () => {
  const cancelled = (overrides: Partial<ServiceOrderRead> = {}) =>
    order({
      state: 'cancelled',
      workshopStatus: 'car_here',
      carStillHere: true,
      cancellation: { cancelledAt: '2026-11-27T08:15:00Z', cancelledBy: 'user-1', cancelledByLabel: 'Sandra Keller', reason: 'Kunde zieht zurück' },
      stay: { ...STAY, orders: [{ id: ORDER_ID, orderNumber: 'WA-2026-0415', state: 'cancelled' }] },
      ...overrides,
    })

  it('a cancelled order whose car is here carries the banner and records who took it, and when', async () => {
    const backend = install(cancelled(), [
      { method: 'POST', match: /\/cancelled-departure$/, handler: () => cancelled({ carStillHere: false, workshopStatus: 'handed_over' }) },
    ])
    const user = userEvent.setup()
    renderPage()
    const banner = await screen.findByTestId('car-still-here')
    expect(banner).toHaveTextContent(t('serviceOrder.carLeaves.bannerTitle'))
    // KAN-1266: the step is the header's one button; the banner only says why.
    expect(within(banner).queryByRole('button')).not.toBeInTheDocument()
    await user.click((await orderHeader()).getByRole('button', { name: t('serviceOrder.carLeaves.action') }))
    const dialog = await screen.findByRole('dialog')
    const who = within(dialog).getByRole('textbox', { name: (n) => n.startsWith(t('serviceOrder.carLeaves.who')) })
    expect(who).toHaveValue(order().contact.label)

    await user.clear(who)
    await user.click(within(dialog).getByRole('button', { name: t('serviceOrder.carLeaves.submit') }))
    expect(await within(dialog).findByText(t('serviceOrder.carLeaves.whoMissing'))).toBeInTheDocument()
    expect(backend.callsTo(/\/cancelled-departure$/, 'POST')).toHaveLength(0)

    await user.type(who, 'Chiara Lombardi')
    await user.click(within(dialog).getByRole('button', { name: t('serviceOrder.carLeaves.submit') }))
    await waitFor(() => expect(backend.callsTo(/\/cancelled-departure$/, 'POST')).toHaveLength(1))
    const call = backend.callsTo(/\/cancelled-departure$/, 'POST')[0]
    const body = call.body as { takenByName: string; departedAt: string }
    expect(body.takenByName).toBe('Chiara Lombardi')
    expect(Number.isNaN(Date.parse(body.departedAt))).toBe(false)
    expect(call.headers.get('If-Match')).toBe('3')
    await waitFor(() => expect(screen.queryByTestId('car-still-here')).toBeNull())
  })

  it('another order holding the car is said in one sentence', async () => {
    install(cancelled(), [
      {
        method: 'POST',
        match: /\/cancelled-departure$/,
        handler: () =>
          status(409, { error: { code: 'conflict', message: 'x', details: { reason: 'service_stay_held_by_other_order', orderNumbers: ['WA-2026-0416'] } } }),
      },
    ])
    const user = userEvent.setup()
    renderPage('?dialog=car-leaves')
    const dialog = await screen.findByRole('dialog')
    await user.click(within(dialog).getByRole('button', { name: t('serviceOrder.carLeaves.submit') }))
    expect(
      await within(dialog).findByText(t('apiRefusal.reasons.service_stay_held_by_other_order', { orderNumbers: 'WA-2026-0416' })),
    ).toBeInTheDocument()
  })

  it('the row menu offers «Fahrzeug geht: festhalten» only while the car of a cancelled order is here', () => {
    const label = t('serviceOrder.carLeaves.action')
    const here = buildServiceOrderRowMenu(t, { state: 'cancelled', carStillHere: true, hasAnswerableJob: true }, { onCarLeaves: () => undefined })
    expect(here.edit?.some((entry) => entry.label === label)).toBe(true)
    const gone = buildServiceOrderRowMenu(t, { state: 'cancelled', carStillHere: false, hasAnswerableJob: true }, { onCarLeaves: () => undefined })
    expect(gone.edit?.some((entry) => entry.label === label) ?? false).toBe(false)
  })
})
