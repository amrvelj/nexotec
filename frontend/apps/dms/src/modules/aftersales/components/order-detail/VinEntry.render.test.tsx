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
import type { ServiceOrderRead, VinOtherOrderRead } from '../../../../api/types'
import { ServiceOrderDetailPage } from '../../pages/ServiceOrderDetailPage'
import { HISTORY, ORDER_ID, order } from '../../test/serviceOrderFixtures'
import { orderHeader } from '../../test/orderPage'

// KAN-862 PR-3b (criterion 3): «VIN eintragen» on the overview and the VIN in «Fahrzeug ist da». The
// desk sees the car's other orders before its VIN, each ticked (Anto, 2026-12-03); the ticked ids are
// sent as `alsoOrderIds`, an unticked order is another car.

const t = (key: string, options?: Record<string, unknown>) => i18n.t(key, options)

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

const BEFORE_VIN = order({
  vinMissing: true,
  vehicleId: null,
  vehicleConfigurationId: 'config-1',
  vehicleLabel: 'ZH 862 002 · Volkswagen Golf 1.5 TSI Life',
  // No record before the VIN, so no reading: the server sends none (`order_read.py`).
  vehicleMileage: null,
})

const OTHERS: VinOtherOrderRead[] = [
  { id: 'order-2', orderNumber: 'SA-2026-00002', state: 'draft', contactLabel: 'Laura Bernasconi', orderDate: '2026-12-03', sameStay: true },
  { id: 'order-3', orderNumber: 'SA-2026-00003', state: 'accepted', contactLabel: 'Reto Wyss', orderDate: '2026-12-02', sameStay: false },
]

const OTHERS_PATH = new RegExp(`^/service-orders/${ORDER_ID}/vin/other-orders$`)

function install(current: ServiceOrderRead, extra: FakeRoute[] = []) {
  return installFakeBackend([
    ...extra,
    me,
    { method: 'GET', match: OTHERS_PATH, handler: () => OTHERS },
    { method: 'GET', match: new RegExp(`^/service-orders/${ORDER_ID}$`), handler: () => current },
    { method: 'GET', match: /\/history$/, handler: () => HISTORY },
  ])
}

const TOO_NEW_FOR_A_CHASSIS_NUMBER = status(422, {
  error: { code: 'unprocessable_entity', message: 'x', details: { reason: 'chassis_number_requires_pre_1981_registration' } },
})

function renderPage(search = '') {
  renderWithProviders(
    <Routes>
      <Route path="/aftersales/orders/:id" element={<ServiceOrderDetailPage />} />
    </Routes>,
    { route: `/aftersales/orders/${ORDER_ID}${search}` },
  )
}

const vinField = (dialog: HTMLElement, label: string) =>
  within(dialog).getByRole('textbox', { name: (n) => n.startsWith(t(label)) })

describe('«VIN eintragen» on the overview (KAN-862 PR-3b)', () => {
  it('lists the car\'s other orders ticked and sends the ones still ticked under If-Match', async () => {
    const entered = order({ vinMissing: false, vehicleId: 'vehicle-1', vehicleConfigurationId: 'config-1', version: 4 })
    const backend = install(BEFORE_VIN, [{ method: 'POST', match: /\/vin$/, handler: () => entered }])
    const user = userEvent.setup()
    renderPage('?tab=overview')

    await user.click(await screen.findByRole('button', { name: t('serviceOrder.vin.enter') }))
    const dialog = await screen.findByRole('dialog')
    const list = await within(dialog).findByTestId('vin-other-orders')
    const boxes = within(list).getAllByRole('checkbox')
    expect(boxes).toHaveLength(2)
    boxes.forEach((box) => expect(box).toBeChecked())
    expect(within(list).getByText(t('serviceOrder.vin.others.sameStay'))).toBeInTheDocument()

    // Unticked, the order in the same stay is another car and leaves that stay.
    await user.click(boxes[0])
    expect(within(dialog).getByTestId('vin-other-order-apart')).toHaveTextContent(t('serviceOrder.vin.others.apartLeavesStay'))

    // Said beside the field, nothing sent: empty, then a shape no VIN or chassis number has.
    await user.click(within(dialog).getByRole('button', { name: t('serviceOrder.vin.submit') }))
    expect(await within(dialog).findByText(t('serviceOrder.vin.missing'))).toBeInTheDocument()
    await user.type(vinField(dialog, 'serviceOrder.vin.field'), 'WVW-1')
    await user.click(within(dialog).getByRole('button', { name: t('serviceOrder.vin.submit') }))
    expect(await within(dialog).findByText(t('serviceOrder.vin.invalid'))).toBeInTheDocument()
    expect(backend.callsTo(/\/vin$/, 'POST')).toHaveLength(0)

    await user.clear(vinField(dialog, 'serviceOrder.vin.field'))
    await user.type(vinField(dialog, 'serviceOrder.vin.field'), 'wvwzzz cdzmw862002')
    await user.click(within(dialog).getByRole('button', { name: t('serviceOrder.vin.submit') }))

    await waitFor(() => expect(backend.callsTo(/\/vin$/, 'POST')).toHaveLength(1))
    const [call] = backend.callsTo(/\/vin$/, 'POST')
    // The list shown goes with it: the server refuses any other list (ADR-242 T22).
    expect(call.body).toEqual({ vin: 'WVWZZZCDZMW862002', alsoOrderIds: ['order-3'], shownOrderIds: ['order-2', 'order-3'] })
    expect(call.headers.get('If-Match')).toBe(String(BEFORE_VIN.version))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    expect(screen.queryByRole('button', { name: t('serviceOrder.vin.enter') })).toBeNull()
  })

  it('reads the list again when the car\'s orders changed meanwhile, says so, and sends the new list', async () => {
    const LATER: VinOtherOrderRead = {
      id: 'order-4', orderNumber: 'SA-2026-00004', state: 'draft', contactLabel: 'Sina Keller', orderDate: '2026-12-03', sameStay: false,
    }
    let reads = 0
    const backend = install(BEFORE_VIN, [
      { method: 'GET', match: OTHERS_PATH, handler: () => (++reads === 1 ? OTHERS : [...OTHERS, LATER]) },
      {
        method: 'POST',
        match: /\/vin$/,
        handler: () => status(409, { error: { code: 'conflict', message: 'x', details: { reason: 'service_order_vin_orders_changed' } } }),
      },
    ])
    const user = userEvent.setup()
    renderPage('?tab=overview')

    await user.click(await screen.findByRole('button', { name: t('serviceOrder.vin.enter') }))
    const dialog = await screen.findByRole('dialog')
    await user.click(within(await within(dialog).findByTestId('vin-other-orders')).getAllByRole('checkbox')[0])
    await user.type(vinField(dialog, 'serviceOrder.vin.field'), 'WVWZZZCDZMW862002')
    await user.click(within(dialog).getByRole('button', { name: t('serviceOrder.vin.submit') }))

    expect(
      await within(dialog).findByText(t('apiRefusal.reasons.service_order_vin_orders_changed')),
    ).toBeInTheDocument()
    // The new list, every order ticked afresh — the order written meanwhile among them.
    await waitFor(() => expect(within(within(dialog).getByTestId('vin-other-orders')).getAllByRole('checkbox')).toHaveLength(3))
    within(within(dialog).getByTestId('vin-other-orders')).getAllByRole('checkbox').forEach((box) => expect(box).toBeChecked())
    await user.click(within(dialog).getByRole('button', { name: t('serviceOrder.vin.submit') }))
    await waitFor(() => expect(backend.callsTo(/\/vin$/, 'POST')).toHaveLength(2))
    expect(backend.callsTo(/\/vin$/, 'POST')[1].body).toEqual({
      vin: 'WVWZZZCDZMW862002',
      alsoOrderIds: ['order-2', 'order-3', 'order-4'],
      shownOrderIds: ['order-2', 'order-3', 'order-4'],
    })
  })

  it('sends nothing while the list could not be read, and reads it again on request', async () => {
    let reads = 0
    const backend = install(BEFORE_VIN, [
      {
        method: 'GET',
        match: OTHERS_PATH,
        handler: () => (++reads === 1 ? status(500, { error: { code: 'internal', message: 'x' } }) : OTHERS),
      },
      { method: 'POST', match: /\/vin$/, handler: () => order({ vinMissing: false }) },
    ])
    const user = userEvent.setup()
    renderPage('?tab=overview')

    await user.click(await screen.findByRole('button', { name: t('serviceOrder.vin.enter') }))
    const dialog = await screen.findByRole('dialog')
    expect(await within(dialog).findByText(t('serviceOrder.vin.others.loadError'))).toBeInTheDocument()
    await user.type(vinField(dialog, 'serviceOrder.vin.field'), 'WVWZZZCDZMW862002')
    await user.click(within(dialog).getByRole('button', { name: t('serviceOrder.vin.submit') }))
    expect(backend.callsTo(/\/vin$/, 'POST')).toHaveLength(0)

    await user.click(within(dialog).getByRole('button', { name: t('common.retry') }))
    expect(await within(dialog).findByTestId('vin-other-orders')).toBeInTheDocument()
  })

  it('sends nothing once a re-read failed, the old list no longer on screen', async () => {
    let reads = 0
    const backend = install(BEFORE_VIN, [
      {
        method: 'GET',
        match: OTHERS_PATH,
        handler: () => (++reads === 1 ? OTHERS : status(500, { error: { code: 'internal', message: 'x' } })),
      },
      {
        method: 'POST',
        match: /\/vin$/,
        handler: () => status(409, { error: { code: 'conflict', message: 'x', details: { reason: 'service_order_vin_orders_changed' } } }),
      },
    ])
    const user = userEvent.setup()
    renderPage('?tab=overview')

    await user.click(await screen.findByRole('button', { name: t('serviceOrder.vin.enter') }))
    const dialog = await screen.findByRole('dialog')
    await within(dialog).findByTestId('vin-other-orders')
    await user.type(vinField(dialog, 'serviceOrder.vin.field'), 'WVWZZZCDZMW862002')
    await user.click(within(dialog).getByRole('button', { name: t('serviceOrder.vin.submit') }))
    expect(await within(dialog).findByText(t('serviceOrder.vin.others.loadError'))).toBeInTheDocument()

    await user.click(within(dialog).getByRole('button', { name: t('serviceOrder.vin.submit') }))
    expect(backend.callsTo(/\/vin$/, 'POST')).toHaveLength(1)
  })

  it('opened again, lists every order ticked again', async () => {
    install(BEFORE_VIN)
    const user = userEvent.setup()
    renderPage('?tab=overview')

    await user.click(await screen.findByRole('button', { name: t('serviceOrder.vin.enter') }))
    let dialog = await screen.findByRole('dialog')
    await user.click(within(await within(dialog).findByTestId('vin-other-orders')).getAllByRole('checkbox')[0])
    expect(within(dialog).getByTestId('vin-other-order-apart')).toBeInTheDocument()
    await user.click(within(dialog).getByRole('button', { name: t('common.cancel') }))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())

    await user.click(screen.getByRole('button', { name: t('serviceOrder.vin.enter') }))
    dialog = await screen.findByRole('dialog')
    const boxes = within(await within(dialog).findByTestId('vin-other-orders')).getAllByRole('checkbox')
    boxes.forEach((box) => expect(box).toBeChecked())
    expect(within(dialog).queryByTestId('vin-other-order-apart')).toBeNull()
  })

  it('says only what stands in the field now: a refusal goes with the VIN it was about, and with the next try (KAN-935)', async () => {
    const backend = install(BEFORE_VIN, [{ method: 'POST', match: /\/vin$/, handler: () => TOO_NEW_FOR_A_CHASSIS_NUMBER }])
    const user = userEvent.setup()
    renderPage('?tab=overview')

    await user.click(await screen.findByRole('button', { name: t('serviceOrder.vin.enter') }))
    const dialog = await screen.findByRole('dialog')
    await within(dialog).findByTestId('vin-other-orders')
    const vin = vinField(dialog, 'serviceOrder.vin.field')
    const submit = () => user.click(within(dialog).getByRole('button', { name: t('serviceOrder.vin.submit') }))
    await user.type(vin, 'WPRBTSTVEN')
    await submit()
    expect(await within(dialog).findByRole('alert')).toHaveTextContent(t('common.chassisNumberNeedsPre1981'))
    await user.clear(vin)
    expect(within(dialog).queryByRole('alert')).toBeNull()
    await submit()
    expect(await within(dialog).findByText(t('serviceOrder.vin.missing'))).toBeInTheDocument()
    expect(within(dialog).queryByRole('alert')).toBeNull()
    expect(backend.callsTo(/\/vin$/, 'POST')).toHaveLength(1)
  })

  it('offers no «VIN eintragen» for a car that has its VIN', async () => {
    install(order({ vinMissing: false }))
    renderPage('?tab=overview')

    expect(await screen.findByText(t('serviceOrder.overview.parties'))).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: t('serviceOrder.vin.enter') })).toBeNull()
  })
})

describe('the VIN in «Fahrzeug ist da» (KAN-862 PR-3b)', () => {
  it('sends the VIN with the other orders still ticked; empty, the car is received without it', async () => {
    const backend = install(BEFORE_VIN, [{ method: 'POST', match: /\/arrival$/, handler: () => order() }])
    const user = userEvent.setup()
    renderPage()

    await user.click((await orderHeader()).getByRole('button', { name: t('serviceOrder.arrival.title') }))
    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).queryByTestId('vin-other-orders')).toBeNull() // asked only once a VIN is typed
    await user.type(within(dialog).getByRole('textbox', { name: (n) => n.startsWith(t('serviceOrder.arrival.mileage')) }), '51000')
    await user.type(vinField(dialog, 'serviceOrder.vin.arrivalField'), 'WVWZZZCDZMW862002')
    const list = await within(dialog).findByTestId('vin-other-orders')
    await user.click(within(list).getAllByRole('checkbox')[1])
    await user.click(within(dialog).getByRole('button', { name: t('serviceOrder.arrival.submit') }))

    await waitFor(() => expect(backend.callsTo(/\/arrival$/, 'POST')).toHaveLength(1))
    expect(backend.callsTo(/\/arrival$/, 'POST')[0].body).toEqual({
      mileage: 51000,
      vin: 'WVWZZZCDZMW862002',
      alsoOrderIds: ['order-2'],
      shownOrderIds: ['order-2', 'order-3'],
    })
  })

  it('says to enter the VIN with «VIN eintragen» when its car is here already', async () => {
    install(BEFORE_VIN, [
      {
        method: 'POST',
        match: /\/arrival$/,
        handler: () => status(409, { error: { code: 'conflict', message: 'x', details: { reason: 'service_order_vin_car_here' } } }),
      },
    ])
    const user = userEvent.setup()
    renderPage()

    await user.click((await orderHeader()).getByRole('button', { name: t('serviceOrder.arrival.title') }))
    const dialog = await screen.findByRole('dialog')
    await user.type(within(dialog).getByRole('textbox', { name: (n) => n.startsWith(t('serviceOrder.arrival.mileage')) }), '51000')
    await user.type(vinField(dialog, 'serviceOrder.vin.arrivalField'), 'WVWZZZCDZMW862002')
    await within(dialog).findByTestId('vin-other-orders')
    await user.click(within(dialog).getByRole('button', { name: t('serviceOrder.arrival.submit') }))

    expect(await within(dialog).findByText(t('apiRefusal.reasons.service_order_vin_car_here'))).toBeInTheDocument()
  })

  it('says only what stands in the fields now: a refusal goes with the next text of the field, and with the next try (KAN-935)', async () => {
    const backend = install(BEFORE_VIN, [{ method: 'POST', match: /\/arrival$/, handler: () => TOO_NEW_FOR_A_CHASSIS_NUMBER }])
    const user = userEvent.setup()
    renderPage()

    await user.click((await orderHeader()).getByRole('button', { name: t('serviceOrder.arrival.title') }))
    const dialog = await screen.findByRole('dialog')
    const mileage = within(dialog).getByRole('textbox', { name: (n) => n.startsWith(t('serviceOrder.arrival.mileage')) })
    const vin = vinField(dialog, 'serviceOrder.vin.arrivalField')
    const submit = () => user.click(within(dialog).getByRole('button', { name: t('serviceOrder.arrival.submit') }))
    const refused = async (times: number) => {
      await submit()
      await waitFor(() => expect(backend.callsTo(/\/arrival$/, 'POST')).toHaveLength(times))
      expect(await within(dialog).findByRole('alert')).toHaveTextContent(t('common.chassisNumberNeedsPre1981'))
    }
    await user.type(mileage, '51000')
    await user.type(vin, 'WPRBTSTVEN')
    await within(dialog).findByTestId('vin-other-orders')

    await refused(1)
    await user.clear(vin)
    expect(within(dialog).queryByRole('alert')).toBeNull()
    await user.type(vin, 'WVW-1')
    await submit()
    expect(await within(dialog).findByText(t('serviceOrder.vin.invalid'))).toBeInTheDocument()
    expect(within(dialog).queryByRole('alert')).toBeNull()

    // The mileage says what is wrong with it while it is typed.
    await user.clear(vin)
    await user.type(vin, 'WPRBTSTVEN')
    await refused(2)
    await user.type(mileage, '-')
    expect(within(dialog).getByText(t('common.mileage.invalid'))).toBeInTheDocument()
    expect(within(dialog).queryByRole('alert')).toBeNull()
  })

  it('asks no VIN for a car that has its VIN', async () => {
    install(order({ vinMissing: false }))
    const user = userEvent.setup()
    renderPage()

    await user.click((await orderHeader()).getByRole('button', { name: t('serviceOrder.arrival.title') }))
    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).queryByRole('textbox', { name: (n) => n.startsWith(t('serviceOrder.vin.arrivalField')) })).toBeNull()
  })
})

// KAN-942 (Anto, 2026-12-24): the plate enters the group's register with the VIN; on another car, the desk
// answers one of three, here and in «Fahrzeug ist da». The register's 409 names the car.
const HOLDER = {
  plateId: 'plate-9', vehicleId: 'vehicle-9', vehicleNumber: 'FZ-2026-00009', vin: 'WVWZZZCDZMW862009',
  validFrom: '2026-01-01', isInterchangeable: false, version: 3,
}

const onOtherCar = (holders: (typeof HOLDER)[]) =>
  status(409, { error: { code: 'conflict', message: 'x', details: { reason: 'plate_current_on_other_vehicle', holders } } })

describe('a plate that is on another car (KAN-942)', () => {
  const WITH_PLATE = { ...BEFORE_VIN, vehiclePlate: 'ZH 862 002' }

  async function ask(first: () => unknown, step: 'vin' | 'arrival' = 'vin') {
    let posts = 0
    const match = new RegExp(`/${step}$`)
    const backend = install(WITH_PLATE, [
      { method: 'POST', match, handler: () => (++posts === 1 ? first() : order({ vinMissing: false, version: 4 })) },
    ])
    const user = userEvent.setup()
    renderPage(step === 'vin' ? '?tab=overview' : '')
    const [open, field, submit] =
      step === 'vin'
        ? ['serviceOrder.vin.enter', 'serviceOrder.vin.field', 'serviceOrder.vin.submit']
        : ['serviceOrder.arrival.title', 'serviceOrder.vin.arrivalField', 'serviceOrder.arrival.submit']
    // «Fahrzeug ist da» stands in the header and in the open section «Annahme» (KAN-1266).
    await user.click(
      step === 'vin' ? await screen.findByRole('button', { name: t(open) }) : (await orderHeader()).getByRole('button', { name: t(open) }),
    )
    const dialog = await screen.findByRole('dialog')
    if (step === 'arrival') {
      await user.type(within(dialog).getByRole('textbox', { name: (n) => n.startsWith(t('serviceOrder.arrival.mileage')) }), '51000')
    }
    await user.type(vinField(dialog, field), 'WVWZZZCDZMW862002')
    await within(dialog).findByTestId('vin-other-orders')
    const send = () => user.click(within(dialog).getByRole('button', { name: t(submit) }))
    await send()
    const question = await within(dialog).findByTestId('plate-question')
    const answer = (key: string, options?: Record<string, unknown>) =>
      user.click(within(question).getByRole('radio', { name: t(key, options) }))
    return { backend, user, dialog, question, send, answer, calls: () => backend.callsTo(match, 'POST'), field }
  }

  it('names the car, preselects nothing, and sends nothing until the desk answers', async () => {
    const { dialog, question, send, calls } = await ask(() => onOtherCar([HOLDER]))

    expect(question).toHaveTextContent('ZH 862 002')
    expect(question).toHaveTextContent('FZ-2026-00009')
    expect(within(dialog).getAllByRole('alert')).toEqual([question]) // the question alone, no refusal beside it
    within(question).getAllByRole('radio').forEach((radio) => expect(radio).not.toBeChecked())
    await send()
    expect(await within(question).findByText(t('serviceOrders.plateQuestion.missing'))).toBeInTheDocument()
    expect(calls()).toHaveLength(1)
  })

  it('«Nein, neues Fahrzeug» moves the plate from exactly the car shown', async () => {
    const { send, answer, calls } = await ask(() => onOtherCar([HOLDER]))
    await answer('serviceOrders.plateQuestion.new')
    await send()

    await waitFor(() => expect(calls()).toHaveLength(2))
    expect(calls()[1].body).toEqual({
      vin: 'WVWZZZCDZMW862002',
      alsoOrderIds: ['order-2', 'order-3'],
      shownOrderIds: ['order-2', 'order-3'],
      plateMoveFrom: [{ plateId: 'plate-9', version: 3 }],
    })
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
  })

  it('«Ja, dieses Fahrzeug» sends the known car\'s own VIN and no answer about the plate', async () => {
    const { send, answer, calls } = await ask(() => onOtherCar([HOLDER]))
    await answer('serviceOrders.plateQuestion.known')
    await send()

    await waitFor(() => expect(calls()).toHaveLength(2))
    expect(calls()[1].body).toEqual({
      vin: 'WVWZZZCDZMW862009', alsoOrderIds: ['order-2', 'order-3'], shownOrderIds: ['order-2', 'order-3'],
    })
  })

  it('«Wechselschild» in «Fahrzeug ist da» joins the two cars', async () => {
    const { send, answer, calls } = await ask(() => onOtherCar([HOLDER]), 'arrival')
    await answer('vehicleDetail.plates.wechselschild')
    await send()

    await waitFor(() => expect(calls()).toHaveLength(2))
    expect(calls()[1].body).toMatchObject({
      mileage: 51000, vin: 'WVWZZZCDZMW862002', plateWechselschildWith: { plateId: 'plate-9', version: 3 },
    })
    expect(calls()[1].body).not.toHaveProperty('plateMoveFrom')
  })

  it('offers no Wechselschild for a plate two cars carry, and either of the two as this car', async () => {
    const second = { ...HOLDER, plateId: 'plate-8', vehicleNumber: 'FZ-2026-00008', vin: 'WVWZZZCDZMW862008' }
    const { question, send, answer, calls } = await ask(() => onOtherCar([HOLDER, second]))

    expect(within(question).queryByRole('radio', { name: t('vehicleDetail.plates.wechselschild') })).toBeNull()
    await answer('serviceOrders.plateQuestion.knownNamed', { vehicle: 'FZ-2026-00008' })
    await send()
    await waitFor(() => expect(calls()).toHaveLength(2))
    expect(calls()[1].body).toMatchObject({ vin: 'WVWZZZCDZMW862008' })
  })

  it('asks afresh once the VIN is edited', async () => {
    const { user, dialog, send, calls, field } = await ask(() => onOtherCar([HOLDER]))
    await user.type(vinField(dialog, field), '{Backspace}3')

    expect(within(dialog).queryByTestId('plate-question')).toBeNull()
    await send()
    await waitFor(() => expect(calls()).toHaveLength(2))
    expect(calls()[1].body).not.toHaveProperty('plateMoveFrom')
  })
})

describe('the car named by its plate (KAN-942)', () => {
  it('shows the VIN on a line of its own in the overview', async () => {
    install(order({ vehicleLabel: 'ZH 862002 · Volkswagen Golf', vehicleVin: 'WVWZZZCDZMW862002' }))
    renderPage('?tab=overview')

    expect(await screen.findByTestId('overview-vin')).toHaveTextContent('WVWZZZCDZMW862002')
  })
})
