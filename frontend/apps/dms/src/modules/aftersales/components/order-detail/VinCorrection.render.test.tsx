// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../../i18n'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import {
  ALL_ENTITLEMENTS,
  ALL_GATED_CAPABILITIES,
  installFakeBackend,
  status,
  type FakeRoute,
} from '../../../../test/fakeBackend'
import type { ServiceOrderHistoryRead, ServiceOrderRead, StayRead, VinCorrectionRead } from '../../../../api/types'
import { ServiceOrderDetailPage } from '../../pages/ServiceOrderDetailPage'
import { HISTORY, ORDER_ID, order } from '../../test/serviceOrderFixtures'

// KAN-935 (ruling 234): «VIN korrigieren» on the overview — where the VIN was entered on the order,
// while the car is in the house and no order of its stay is «Rechnungsbereit», with a reason; the desk
// sees the orders that move and says which further ones of the stay are this car's.

const t = (key: string, options?: Record<string, unknown>) => i18n.t(key, options)

const me = (writable: string[] = ALL_GATED_CAPABILITIES): FakeRoute => ({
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
    writableCapabilities: writable,
  }),
})

const WRONG = 'WVWZZZCDZMW862002'
const RIGHT = 'WVWZZZCDZMW862003'

const stay = (overrides: Partial<StayRead> = {}): StayRead => ({
  id: 'stay-1', arrivedAt: '2026-12-10T07:30:00Z', arrivedBy: 'user-1', arrivedByLabel: 'Sandra Keller', arrivalChannel: 'desk',
  arrivalMileage: 51000, previousMileage: null, mileageBelowPrevious: false, keyTag: null, parkingPlace: null, remark: null,
  departedAt: null, orders: [{ id: ORDER_ID, orderNumber: 'WA-2026-0406', state: 'draft' }],
  ...overrides,
})

const ENTERED = order({
  vinMissing: false,
  vehicleId: 'vehicle-1',
  vehicleConfigurationId: 'config-1',
  vehicleLabel: `Volkswagen Golf · ${WRONG}`,
  state: 'accepted',
  stay: stay(),
})

const SCOPE: VinCorrectionRead = {
  vin: WRONG,
  plate: 'ZH 111 111',
  orders: [
    { id: 'order-2', orderNumber: 'SA-2026-00002', state: 'draft', contactLabel: 'Laura Bernasconi', orderDate: '2026-12-10', vehicleConfigurationId: 'config-1', plate: 'ZH 111 111', alwaysFollows: true, proposed: true },
    { id: 'order-3', orderNumber: 'SA-2026-00003', state: 'accepted', contactLabel: 'Reto Wyss', orderDate: '2026-12-10', vehicleConfigurationId: null, plate: null, alwaysFollows: false, proposed: true },
    { id: 'order-4', orderNumber: 'SA-2026-00004', state: 'accepted', contactLabel: 'Sina Keller', orderDate: '2026-12-02', vehicleConfigurationId: null, plate: null, alwaysFollows: false, proposed: false },
  ],
}

const PATH = new RegExp(`^/service-orders/${ORDER_ID}/vin-correction$`)
const refused = (details: Record<string, unknown>) => status(409, { error: { code: 'conflict', message: 'x', details } })

function install(current: ServiceOrderRead, extra: FakeRoute[] = [], who = me()) {
  return installFakeBackend([
    ...extra,
    who,
    { method: 'GET', match: PATH, handler: () => SCOPE },
    { method: 'GET', match: new RegExp(`^/service-orders/${ORDER_ID}$`), handler: () => current },
    { method: 'GET', match: /\/history$/, handler: () => HISTORY },
  ])
}

function renderPage(tab = 'overview') {
  renderWithProviders(
    <Routes>
      <Route path="/aftersales/orders/:id" element={<ServiceOrderDetailPage />} />
    </Routes>,
    { route: `/aftersales/orders/${ORDER_ID}?tab=${tab}` },
  )
}

const openButton = () => screen.findByRole('button', { name: t('serviceOrder.vinCorrection.open') })
const field = (dialog: HTMLElement, label: string) => within(dialog).getByRole('textbox', { name: (n) => n.startsWith(t(label)) })
const submit = (dialog: HTMLElement) => within(dialog).getByRole('button', { name: t('serviceOrder.vinCorrection.submit') })

async function openDialog(user: ReturnType<typeof userEvent.setup>) {
  await user.click(await openButton())
  const dialog = await screen.findByRole('dialog')
  await within(dialog).findByTestId('vin-correction-choose')
  return dialog
}

describe('«VIN korrigieren» on the overview (KAN-935)', () => {
  it('says what moves, lists the orders that follow, and sends the corrected VIN with its reason', async () => {
    const corrected = { ...ENTERED, vehicleId: 'vehicle-2', vehicleLabel: `Volkswagen Golf · ${RIGHT}`, version: 9 }
    const backend = install(ENTERED, [{ method: 'POST', match: PATH, handler: () => corrected }])
    const user = userEvent.setup()
    renderPage()
    const dialog = await openDialog(user)

    expect(within(dialog).getByText(t('serviceOrder.vinCorrection.body'))).toBeInTheDocument()
    expect(within(dialog).getByTestId('vin-correction-current')).toHaveTextContent(WRONG)
    // An order naming the car the VIN was entered on always moves: no choice is offered.
    const follow = within(dialog).getByTestId('vin-correction-follow')
    expect(within(follow).getByText('SA-2026-00002')).toBeInTheDocument()
    expect(within(follow).queryByRole('checkbox')).toBeNull()
    // The others start as the server proposes; an unticked one is the other car's and leaves the stay.
    const boxes = within(within(dialog).getByTestId('vin-correction-choose')).getAllByRole('checkbox')
    expect(boxes.map((box) => (box as HTMLInputElement).checked)).toEqual([true, false])
    expect(within(dialog).getAllByTestId('vin-correction-apart')).toHaveLength(1)
    await user.click(boxes[0])
    await user.click(boxes[1])

    // Said beside the fields, nothing sent: empty, then the VIN the car has already.
    await user.click(submit(dialog))
    expect(await within(dialog).findByText(t('serviceOrder.vinCorrection.missing'))).toBeInTheDocument()
    expect(within(dialog).getByText(t('serviceOrder.vinCorrection.reasonMissing'))).toBeInTheDocument()
    await user.type(field(dialog, 'serviceOrder.vinCorrection.newVin'), WRONG)
    await user.type(field(dialog, 'serviceOrder.vinCorrection.reason'), '  Zahlendreher  ')
    await user.click(submit(dialog))
    expect(await within(dialog).findByText(t('apiRefusal.reasons.vin_unchanged'))).toBeInTheDocument()
    expect(backend.callsTo(PATH, 'POST')).toHaveLength(0)

    await user.clear(field(dialog, 'serviceOrder.vinCorrection.newVin'))
    await user.type(field(dialog, 'serviceOrder.vinCorrection.newVin'), 'wvwzzz cdzmw862003')
    await user.click(submit(dialog))
    await waitFor(() => expect(backend.callsTo(PATH, 'POST')).toHaveLength(1))
    const [call] = backend.callsTo(PATH, 'POST')
    expect(call.body).toEqual({
      newVin: RIGHT,
      reason: 'Zahlendreher',
      alsoOrderIds: ['order-2', 'order-4'],
      shownOrderIds: ['order-2', 'order-3', 'order-4'],
    })
    expect(call.headers.get('If-Match')).toBe(String(ENTERED.version))
    expect(call.headers.get('Idempotency-Key')).toBeTruthy()
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    expect(screen.getByRole('link', { name: `Volkswagen Golf · ${RIGHT}` })).toBeInTheDocument()
  })

  it('ticks the orders of one car that was typed for itself together, and says they may be of another visit', async () => {
    const [follows, since, older] = SCOPE.orders
    const typed = { ...since, vehicleConfigurationId: 'config-2' }
    const scope = {
      ...SCOPE,
      orders: [follows, typed, older, { ...typed, id: 'order-5', orderNumber: 'SA-2026-00005', state: 'cancelled' as const }],
    }
    const backend = install(ENTERED, [
      { method: 'GET', match: PATH, handler: () => scope },
      { method: 'POST', match: PATH, handler: () => ({ ...ENTERED, version: 9 }) },
    ])
    const user = userEvent.setup()
    renderPage()
    const dialog = await openDialog(user)
    const choose = within(dialog).getByTestId('vin-correction-choose')
    expect(within(choose).getByText('Weitere Aufträge mit der bisherigen VIN')).toBeInTheDocument()
    const ticks = () => within(choose).getAllByRole('checkbox').map((box) => (box as HTMLInputElement).checked)
    expect(ticks()).toEqual([true, false, true])
    await user.click(within(choose).getAllByRole('checkbox')[2])
    expect(ticks()).toEqual([false, false, false])
    await user.click(within(choose).getAllByRole('checkbox')[0])
    expect(ticks()).toEqual([true, false, true])

    await user.type(field(dialog, 'serviceOrder.vinCorrection.newVin'), RIGHT)
    await user.type(field(dialog, 'serviceOrder.vinCorrection.reason'), 'Zahlendreher')
    await user.click(submit(dialog))
    await waitFor(() => expect(backend.callsTo(PATH, 'POST')).toHaveLength(1))
    expect(backend.callsTo(PATH, 'POST')[0].body).toMatchObject({ alsoOrderIds: ['order-2', 'order-3', 'order-5'] })
  })

  it('shows the plate each car was typed with, and says whose car a refusal is about', async () => {
    const [follows, since, older] = SCOPE.orders
    const theirs = { ...older, vehicleConfigurationId: 'config-2', plate: 'BE 222 222' }
    install(ENTERED, [
      { method: 'GET', match: PATH, handler: () => ({ ...SCOPE, orders: [follows, since, theirs] }) },
      {
        method: 'POST',
        match: PATH,
        handler: () => refused({ reason: 'chassis_number_requires_pre_1981_registration', carOfOrderNumbers: ['SA-2026-00004'] }),
      },
    ])
    const user = userEvent.setup()
    renderPage()
    const dialog = await openDialog(user)
    expect(within(dialog).getByTestId('vin-correction-current').parentElement).toHaveTextContent('ZH 111 111')
    expect(within(dialog).getByTestId('vin-correction-follow')).toHaveTextContent('ZH 111 111')
    const [chosen, other] = within(within(dialog).getByTestId('vin-correction-choose')).getAllByRole('checkbox')
    expect(other).toHaveAccessibleName(expect.stringContaining('BE 222 222'))
    expect(chosen).not.toHaveAccessibleName(expect.stringMatching(/ZH 111 111|BE 222 222/))

    await user.type(field(dialog, 'serviceOrder.vinCorrection.newVin'), '1190441001')
    await user.type(field(dialog, 'serviceOrder.vinCorrection.reason'), 'Zahlendreher')
    await user.click(submit(dialog))
    expect(await within(dialog).findByText(t('common.chassisNumberNeedsPre1981'))).toBeInTheDocument()
    expect(within(dialog).getByText(t('serviceOrder.vinCorrection.refusedFor', { orderNumbers: 'SA-2026-00004' }))).toBeInTheDocument()
  })

  it('says a refusal in the user language, the orders it names among it, and stays open', async () => {
    install(ENTERED, [
      {
        method: 'POST',
        match: PATH,
        handler: () => refused({ reason: 'service_order_vin_correction_ready_for_billing', orderNumbers: ['SA-2026-00009'] }),
      },
    ])
    const user = userEvent.setup()
    renderPage()
    const dialog = await openDialog(user)
    await user.type(field(dialog, 'serviceOrder.vinCorrection.newVin'), RIGHT)
    await user.type(field(dialog, 'serviceOrder.vinCorrection.reason'), 'Zahlendreher')
    await user.click(submit(dialog))

    expect(
      await within(dialog).findByText(
        t('apiRefusal.reasons.service_order_vin_correction_ready_for_billing', { orderNumbers: 'SA-2026-00009' }),
      ),
    ).toBeInTheDocument()
  })

  it('says only what stands in the field now: a refusal goes with the VIN it was about, and with the next try', async () => {
    const backend = install(ENTERED, [
      { method: 'POST', match: PATH, handler: () => status(422, { error: { code: 'unprocessable_entity', message: 'x', details: { reason: 'chassis_number_requires_pre_1981_registration' } } }) },
    ])
    const user = userEvent.setup()
    renderPage()
    const dialog = await openDialog(user)
    const vin = field(dialog, 'serviceOrder.vinCorrection.newVin')
    const reason = field(dialog, 'serviceOrder.vinCorrection.reason')
    const refusal = () => within(dialog).queryByRole('alert')
    await user.type(vin, 'WPRBTSTVEN')
    await user.type(reason, 'Zahlendreher')
    await user.click(submit(dialog))
    expect(await within(dialog).findByRole('alert')).toHaveTextContent(t('common.chassisNumberNeedsPre1981'))

    // The next try is stopped beside another field: the last answer does not stay under it.
    await user.clear(reason)
    await user.click(submit(dialog))
    expect(within(dialog).getByText(t('serviceOrder.vinCorrection.reasonMissing'))).toBeInTheDocument()
    expect(refusal()).toBeNull()

    await user.type(reason, 'Zahlendreher')
    await user.click(submit(dialog))
    await waitFor(() => expect(refusal()).not.toBeNull())
    await user.clear(vin)
    expect(refusal()).toBeNull()
    await user.type(vin, WRONG)
    await user.click(submit(dialog))
    expect(await within(dialog).findByText(t('apiRefusal.reasons.vin_unchanged'))).toBeInTheDocument()
    expect(refusal()).toBeNull()
    expect(backend.callsTo(PATH, 'POST')).toHaveLength(2)
  })

  it('reads the orders again when they changed meanwhile, and sends the new list', async () => {
    let reads = 0
    const later = { ...SCOPE, orders: SCOPE.orders.slice(0, 2) }
    const backend = install(ENTERED, [
      { method: 'GET', match: PATH, handler: () => (++reads === 1 ? SCOPE : later) },
      { method: 'POST', match: PATH, handler: () => refused({ reason: 'service_order_vin_orders_changed' }) },
    ])
    const user = userEvent.setup()
    renderPage()
    const dialog = await openDialog(user)
    await user.type(field(dialog, 'serviceOrder.vinCorrection.newVin'), RIGHT)
    await user.type(field(dialog, 'serviceOrder.vinCorrection.reason'), 'Zahlendreher')
    await user.click(submit(dialog))

    expect(await within(dialog).findByText(t('apiRefusal.reasons.service_order_vin_orders_changed'))).toBeInTheDocument()
    await waitFor(() => expect(within(within(dialog).getByTestId('vin-correction-choose')).getAllByRole('checkbox')).toHaveLength(1))
    await user.click(submit(dialog))
    await waitFor(() => expect(backend.callsTo(PATH, 'POST')).toHaveLength(2))
    expect(backend.callsTo(PATH, 'POST')[1].body).toMatchObject({
      alsoOrderIds: ['order-2', 'order-3'],
      shownOrderIds: ['order-2', 'order-3'],
    })
  })

  it('sends nothing while the orders could not be read, and reads them again on request', async () => {
    let reads = 0
    const backend = install(ENTERED, [
      {
        method: 'GET',
        match: PATH,
        handler: () => (++reads === 1 ? status(500, { error: { code: 'internal', message: 'x' } }) : SCOPE),
      },
    ])
    const user = userEvent.setup()
    renderPage()
    await user.click(await openButton())
    const dialog = await screen.findByRole('dialog')
    expect(await within(dialog).findByText(t('serviceOrder.vinCorrection.orders.loadError'))).toBeInTheDocument()
    await user.type(field(dialog, 'serviceOrder.vinCorrection.newVin'), RIGHT)
    await user.type(field(dialog, 'serviceOrder.vinCorrection.reason'), 'Zahlendreher')
    await user.click(submit(dialog))
    expect(backend.callsTo(PATH, 'POST')).toHaveLength(0)

    await user.click(within(dialog).getByRole('button', { name: t('common.retry') }))
    expect(await within(dialog).findByTestId('vin-correction-follow')).toBeInTheDocument()
  })
})

describe('where «VIN korrigieren» is offered (KAN-935)', () => {
  const disabled: [string, ServiceOrderRead, () => string][] = [
    ['the car has not arrived', order({ ...ENTERED, stay: null }), () => t('serviceOrder.vinCorrection.carNotHere')],
    [
      'the car has left',
      order({ ...ENTERED, stay: stay({ departedAt: '2026-12-11T16:00:00Z' }) }),
      () => t('serviceOrder.vinCorrection.carNotHere'),
    ],
    [
      'another order of the stay is «Rechnungsbereit»',
      order({
        ...ENTERED,
        stay: stay({ orders: [...stay().orders, { id: 'order-9', orderNumber: 'SA-2026-00009', state: 'ready_for_billing' }] }),
      }),
      () => t('apiRefusal.reasons.service_order_vin_correction_ready_for_billing', { orderNumbers: 'SA-2026-00009' }),
    ],
    ['the order is frozen', order({ ...ENTERED, state: 'ready_for_billing' }), () => t('serviceOrder.actions.frozen')],
  ]

  it.each(disabled)('is disabled and says why when %s', async (_when, current, why) => {
    install(current)
    const user = userEvent.setup()
    renderPage()
    const button = await openButton()
    expect(button).toBeDisabled()
    await user.hover(button.parentElement as HTMLElement)
    expect(await screen.findByText(why())).toBeInTheDocument()
  })

  it.each([
    ['a car chosen among the vehicles', order({ ...ENTERED, vehicleConfigurationId: null })],
    ['a car before its VIN', order({ ...ENTERED, vinMissing: true, vehicleId: null })],
  ])('is not offered on %s', async (_what, current) => {
    install(current)
    renderPage()
    expect(await screen.findByText(t('serviceOrder.overview.parties'))).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: t('serviceOrder.vinCorrection.open') })).toBeNull()
  })

  it('is hidden from a role that may not write workshop orders (ADR-104)', async () => {
    install(ENTERED, [], me(ALL_GATED_CAPABILITIES.filter((key) => key !== 'service_orders')))
    renderPage()
    expect(await screen.findByText(t('serviceOrder.overview.parties'))).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: t('serviceOrder.vinCorrection.open') })).toBeNull()
  })
})

describe('the corrected VIN in the order history (KAN-935)', () => {
  it('names the action, its reason, the car before and after, and the other order', async () => {
    const entry = (id: string, action: string, before: Record<string, unknown> | null, after: Record<string, unknown>, reason: string | null) => ({
      id, action, actorId: 'user-1', actorLabel: 'Sandra Keller', before, after, reason, createdAt: '2026-12-10T10:00:00Z',
    })
    const history: ServiceOrderHistoryRead = {
      items: [
        entry('h-1', 'service_order_vin_corrected', { vehicleLabel: `Golf · ${WRONG}` }, { vehicleLabel: `Golf · ${RIGHT}` }, 'Zahlendreher'),
        entry('h-2', 'service_order_joined_stay', null, { stayId: 's-2', vinCorrectedOn: 'SA-2026-00002' }, null),
        entry('h-3', 'service_order_left_stay', { stayId: 's-1' }, { toldApartFrom: 'SA-2026-00003', vinCorrectedOn: 'SA-2026-00003' }, null),
      ],
    }
    install(ENTERED, [{ method: 'GET', match: /\/history$/, handler: () => history }])
    renderPage('history')

    expect(await screen.findByText(t('serviceOrder.history.actions.service_order_vin_corrected'))).toBeInTheDocument()
    expect(screen.getByText(t('serviceOrder.history.reason', { reason: 'Zahlendreher' }))).toBeInTheDocument()
    expect(screen.getByText((_, el) => el?.tagName === 'P' && (el.textContent ?? '').endsWith(`Golf · ${WRONG} → Golf · ${RIGHT}`))).toBeInTheDocument()
    expect(screen.getByText(t('serviceOrder.history.vin.correctedOn', { order: 'SA-2026-00002' }))).toBeInTheDocument()
    expect(screen.getByText(t('serviceOrder.history.vin.toldApartOnCorrection', { order: 'SA-2026-00003' }))).toBeInTheDocument()
    expect(screen.queryByText(t('serviceOrder.history.vin.correctedOn', { order: 'SA-2026-00003' }))).toBeNull()
    expect(screen.queryByText(t('serviceOrder.history.otherAction'))).toBeNull()
  })

  it('names the VIN before and after beside a car named by its plate (KAN-942)', async () => {
    const car = { vehicleLabel: 'ZH 862 002 · Volkswagen Golf' }
    const history: ServiceOrderHistoryRead = {
      items: [
        {
          id: 'h-1', action: 'service_order_vin_corrected', actorId: 'user-1', actorLabel: 'Sandra Keller', reason: 'Zahlendreher',
          before: { ...car, vehicleVin: WRONG }, after: { ...car, vehicleVin: RIGHT }, createdAt: '2026-12-10T10:00:00Z',
        },
      ],
    }
    install(ENTERED, [{ method: 'GET', match: /\/history$/, handler: () => history }])
    renderPage('history')

    expect(await screen.findByTestId('history-entry')).toHaveTextContent(`${t('serviceOrder.history.fields.vehicleVin')}: ${WRONG} → ${RIGHT}`)
  })
})
