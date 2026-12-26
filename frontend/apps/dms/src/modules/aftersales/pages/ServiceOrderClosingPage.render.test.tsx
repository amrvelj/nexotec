// @vitest-environment jsdom
import { afterAll, beforeAll, describe, expect, it } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { cleanup, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { ALL_ENTITLEMENTS, ALL_GATED_CAPABILITIES, installFakeBackend, status, type FakeRoute } from '../../../test/fakeBackend'
import type { BillingRead, ServiceOrderRead, StayRead } from '../../../api/types'
import { HISTORY, LABOUR_BY_TIME, ORDER_ID, order } from '../test/serviceOrderFixtures'
import { formatBillMinutes } from '../components/order-detail/billingTime'
import { ServiceOrderClosingPage } from './ServiceOrderClosingPage'
import { ServiceOrderDetailPage } from './ServiceOrderDetailPage'

// KAN-1266: «Abschluss», the workshop order's process up to «Rechnungsbereit» (D11, KAN-816) and the
// handover (D12) — the server's one review said on numbered cards and in the process bar, the time to
// bill per position by time chosen with one press, the customer's total beside them; «Rechnungsbereit»
// asks once naming the warnings and is sent under If-Match; afterwards the package as it was made,
// «Rechnungsbereit zurücknehmen» with its reason, the versions. The quality check's own tests are in
// `components/order-closing/QualityCheckCard.render.test.tsx`.

const t = (key: string, options?: Record<string, unknown>) => i18n.t(key, options)
const ORDER_PATH = new RegExp(`^/service-orders/${ORDER_ID}$`)
const BILLING_PATH = new RegExp(`^/service-orders/${ORDER_ID}/billing$`)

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

function billing(overrides: Partial<BillingRead> = {}): BillingRead {
  return {
    orderId: ORDER_ID,
    version: 7,
    readyForBilling: false,
    stops: [],
    warnings: [],
    times: [
      {
        positionId: 'pos-1', jobId: 'job-1', jobName: 'Service', jobAdditionNumber: null, text: 'Bremsen', done: true, timeUnit: 'hours',
        offeredMinutes: '90.00', countedMinutes: '37.00', countedBeforeFailMinutes: null,
        proposalCountedMinutes: '45.00', proposalCountedBeforeFailMinutes: null, chosen: null,
      },
    ],
    stepMinutes: 15,
    totals: {
      net: '225.00', vatLines: [{ rate: '8.10', net: '225.00', vat: '18.23' }], vat: '18.23', total: '243.23',
      rounding: '0.02', roundedTotal: '243.25',
    },
    costCeiling: null,
    paymentTerms: { code: null, days: 30, source: 'dealership_default', locked: false, contactCode: null, orderCode: null },
    package: null,
    packageVersions: [],
    ...overrides,
  }
}

const HERE: StayRead = {
  id: 'stay-1', arrivedAt: '2026-11-27T07:30:00Z', arrivedBy: 'user-1', arrivedByLabel: 'Sandra Keller', arrivalChannel: 'desk',
  arrivalMileage: 63100, previousMileage: 63000, mileageBelowPrevious: false, keyTag: null, parkingPlace: null, remark: null,
  departedAt: null, orders: [{ id: ORDER_ID, orderNumber: 'WA-2026-0406', state: 'ready_for_billing' }],
}
const CLOCK = {
  id: 'clock-1', serviceOrderId: ORDER_ID, orderNumber: 'WA-2026-0406', jobId: 'job-1', jobName: 'Service', jobAdditionNumber: null,
  positionId: 'pos-1', positionText: 'Bremsen', userId: 'user-marco', userLabel: 'Marco Gerber', startedAt: '2026-11-27T08:00:00Z',
  stoppedAt: '2026-11-27T08:37:00Z', stopCause: 'by_person', clockedMinutes: '37.00', countedMinutes: '37.00', countedTimeFactor: null, corrections: [],
}
/** The work is done and no position needs a check. */
const doneOrder = (overrides: Partial<ServiceOrderRead> = {}) =>
  order({ version: 7, stay: HERE, workshopStatus: 'work_done', qualityCheckRefusal: 'service_order_check_not_needed', ...overrides })
const readyOrder = (overrides: Partial<ServiceOrderRead> = {}) =>
  doneOrder({ version: 9, state: 'ready_for_billing', workshopStatus: 'ready_for_pickup', qualityCheckRefusal: 'service_order_frozen', ...overrides })
/** Every labour position's time is chosen: nothing is left to do on the page. */
const chosenTimes = (): BillingRead['times'] => [
  { ...billing().times[0], chosen: { choice: 'offered', minutes: '90.00', chosenAt: '2026-12-01T10:00:00Z', chosenBy: 'user-1' } },
]
const NOT_CHOSEN = { reason: 'service_order_billing_time_not_chosen', message: 'x', jobIds: [], positionIds: ['pos-1'] }

/** The page, its reads answered by `current`; a write of a test's own (`extra`) may change it. */
function renderPage(current: BillingRead | (() => BillingRead), extra: FakeRoute[] = [], shown: ServiceOrderRead | (() => ServiceOrderRead) = doneOrder(), canWrite = true) {
  const backend = installFakeBackend([
    ...extra,
    canWrite ? me : { ...me, handler: () => ({ ...(me.handler as () => object)(), writableCapabilities: [] }) },
    { method: 'GET', match: BILLING_PATH, handler: () => (typeof current === 'function' ? current() : current) },
    { method: 'GET', match: ORDER_PATH, handler: () => (typeof shown === 'function' ? shown() : shown) },
    { method: 'GET', match: /\/clocks$/, handler: () => [] },
    { method: 'GET', match: /\/history$/, handler: () => HISTORY },
  ])
  renderWithProviders(
    <Routes>
      <Route path="/aftersales/orders/:id" element={<ServiceOrderDetailPage />} />
      <Route path="/aftersales/orders/:id/closing" element={<ServiceOrderClosingPage />} />
    </Routes>,
    { route: `/aftersales/orders/${ORDER_ID}/closing` },
  )
  return backend
}

/** The process bar, once the billing is there. */
const bar = async () => {
  await screen.findByTestId('order-closing')
  return within(document.querySelector('[data-process-bar]') as HTMLElement)
}
const readyButton = async () => (await bar()).getByRole('button', { name: t('serviceOrderBilling.confirm.button') })
/** One card of the page by its title. */
const card = (title: string) => screen.findByRole('region', { name: t(title) })
const timeGroup = async (position = 'Bremsen') => within(await screen.findByRole('group', { name: t('serviceOrderClosing.times.group', { position }) }))
const filled = () => screen.queryAllByRole('button').filter((b) => b.getAttribute('data-variant') === 'filled')

describe('«Abschluss» (KAN-1266): D11 «Rechnungsbereit» (KAN-816)', () => {
  // KAN-902: the package's time reads on the Betrieb's clock whatever the browser's zone — pinned off Zurich.
  let tz: string | undefined
  beforeAll(() => {
    tz = process.env.TZ
    process.env.TZ = 'America/New_York'
  })
  afterAll(() => {
    if (tz === undefined) delete process.env.TZ
    else process.env.TZ = tz
  })

  it('names the car and the customer, and says what is open: grey first, red once pressed too early, and nothing is sent', async () => {
    const backend = renderPage(
      billing({
        stops: [NOT_CHOSEN],
        warnings: [{ reason: 'service_order_billing_above_cost_ceiling', message: 'x', jobIds: [], positionIds: [] }],
      }),
    )

    expect(await screen.findByRole('heading', { name: 'Abschluss: Mercedes-Benz GLC · W1KBMRB80MN6DTN3X' })).toBeInTheDocument()
    expect(screen.getByText('Reto Wyss · WA-2026-0406')).toBeInTheDocument()
    const footer = await bar()
    expect(footer.getByText('Noch offen: Zeit zu verrechnen bei einer Arbeit.')).toBeInTheDocument()
    expect(await card('serviceOrderClosing.times.title')).toHaveAttribute('data-state', 'open')
    expect(await card('serviceOrder.qualityCheck.title')).toHaveAttribute('data-state', 'done')
    expect(screen.queryByTestId('billing-stops')).not.toBeInTheDocument()
    const warnings = screen.getByTestId('billing-warnings')
    expect(within(warnings).getByText(t('serviceOrderBilling.reasons.service_order_billing_above_cost_ceiling'))).toBeInTheDocument()
    // Below the times: it can come with a choice, and never moves the pill pressed (`e2e-layout/closingTimes.layout.ts`).
    expect((await card('serviceOrderClosing.times.title')).compareDocumentPosition(warnings) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()

    const reads = backend.callsTo(BILLING_PATH, 'GET').length
    const press = await readyButton()
    expect(press).toBeEnabled()
    await userEvent.setup().click(press)
    expect(footer.getByRole('alert')).toHaveTextContent('Es fehlt noch: Zeit zu verrechnen bei einer Arbeit.')
    expect(await card('serviceOrderClosing.times.title')).toHaveFocus()
    expect(backend.calls.filter((c) => c.method === 'POST')).toHaveLength(0)
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    // What is open may have been settled elsewhere: the review is asked again.
    await waitFor(() => expect(backend.callsTo(BILLING_PATH, 'GET').length).toBeGreaterThan(reads))
  })

  // Every car is named by its plate first (Anto, 2.12.2026; KAN-942), a name stored before that included.
  it.each([
    ['before its VIN', { vinMissing: true, vehicleId: null, vehicleLabel: 'VD 700202 · Seat Leon ST 1.5 TSI FR', vehiclePlate: 'VD 700202' }, 'VD 700202 · Seat Leon ST 1.5 TSI FR'],
    ['with its VIN', { vehiclePlate: 'ZH 123456', vehicleLabel: 'ZH 123456 · Mercedes-Benz GLC' }, 'ZH 123456 · Mercedes-Benz GLC'],
    ['whose stored name has no plate yet', { vehiclePlate: 'ZH 123456' }, 'ZH 123456 · Mercedes-Benz GLC · W1KBMRB80MN6DTN3X'],
  ])('names a car %s with its plate once', async (_which, overrides, car) => {
    renderPage(billing(), [], doneOrder(overrides))
    expect(await screen.findByRole('heading', { name: `Abschluss: ${car}` })).toBeInTheDocument()
  })

  it('what only the order can settle stands on top, in the bar too, with the way to the order', async () => {
    renderPage(
      billing({ times: [], stops: [
        { reason: 'service_order_billing_vin_missing', message: 'x', jobIds: [], positionIds: [] },
        { reason: 'service_order_billing_work_not_done', message: 'x', jobIds: [], positionIds: ['pos-1'] },
      ] }),
    )
    const stops = within(await screen.findByTestId('billing-stops'))
    expect(stops.getByText(t('serviceOrderBilling.reasons.service_order_billing_vin_missing'))).toBeInTheDocument()
    expect((await bar()).getByText('Noch offen: VIN eintragen, Arbeit nicht fertig.')).toBeInTheDocument()
    await userEvent.setup().click(stops.getByRole('button', { name: t('serviceOrderClosing.doInOrder') }))
    expect(await screen.findByRole('region', { name: t('serviceOrder.tabs.positions') })).toBeInTheDocument()
  })

  it('the bar holds the one filled button, in every state', async () => {
    renderPage(billing({ stops: [NOT_CHOSEN] }))
    expect(filled()).toHaveLength(0)
    const press = await readyButton()
    expect(filled()).toEqual([press])
  })

  it('no time is chosen for the user; the total says it is a preview, then that it uses the chosen time', async () => {
    let current = billing({ stops: [NOT_CHOSEN] })
    const backend = renderPage(() => current, [
      { method: 'PUT', match: /\/positions\/pos-1\/time-to-bill$/, handler: () => (current = billing({ version: 7, times: chosenTimes() })) },
    ])
    const user = userEvent.setup()
    const pills = await timeGroup()
    for (const pill of pills.getAllByRole('button')) expect(pill).toHaveAttribute('aria-pressed', 'false')
    expect(pills.getAllByRole('button').map((b) => b.textContent)).toEqual(['Angeboten 1 h 30 min', 'Angerechnet 45 min', 'Andere'])
    expect(screen.getByTestId('billing-totals-note')).toHaveTextContent(t('serviceOrderClosing.totals.preview'))
    expect(screen.getByTestId('billing-total')).toHaveTextContent('243.25')

    await user.click(pills.getByRole('button', { name: 'Angeboten 1 h 30 min' }))

    await waitFor(() => expect(backend.callsTo(/time-to-bill$/, 'PUT')).toHaveLength(1))
    const [call] = backend.callsTo(/time-to-bill$/, 'PUT')
    expect(call.body).toEqual({ choice: 'offered' })
    expect(call.headers.get('If-Match')).toBe('7')
    expect(await screen.findByText(t('serviceOrderClosing.totals.chosen'))).toBeInTheDocument()
    expect((await timeGroup()).getByRole('button', { name: 'Angeboten 1 h 30 min' })).toHaveAttribute('aria-pressed', 'true')
    expect(await card('serviceOrderClosing.times.title')).toHaveAttribute('data-state', 'done')
    expect(await (await bar()).findByText('Alles erledigt.')).toBeInTheDocument()
  })

  it('another choice opens the one made and takes the new one, each under the version just read', async () => {
    let current = billing({ times: chosenTimes() })
    const backend = renderPage(() => current, [
      { method: 'DELETE', match: /\/positions\/pos-1\/time-to-bill$/, handler: () => (current = billing({ version: 8 })) },
      {
        method: 'PUT', match: /\/positions\/pos-1\/time-to-bill$/,
        handler: () => (current = billing({ version: 9, times: [{ ...billing().times[0], chosen: { choice: 'counted', minutes: '45.00', chosenAt: '2026-12-01T10:00:00Z', chosenBy: 'user-1' } }] })),
      },
    ])
    await userEvent.setup().click((await timeGroup()).getByRole('button', { name: 'Angerechnet 45 min' }))

    await waitFor(() => expect(backend.callsTo(/time-to-bill$/, 'PUT')).toHaveLength(1))
    expect(backend.callsTo(/time-to-bill$/, 'DELETE')[0].headers.get('If-Match')).toBe('7')
    expect(backend.callsTo(/time-to-bill$/, 'PUT')[0].headers.get('If-Match')).toBe('8')
    await waitFor(async () => expect((await timeGroup()).getByRole('button', { name: 'Angerechnet 45 min' })).toHaveAttribute('aria-pressed', 'true'))
  })

  it('«Andere»: typed in minutes; without them it says so beside the field and sends nothing', async () => {
    const backend = renderPage(billing({ stops: [NOT_CHOSEN] }), [
      { method: 'PUT', match: /\/positions\/pos-1\/time-to-bill$/, handler: () => billing({ times: chosenTimes() }) },
    ])
    const user = userEvent.setup()

    await user.click((await timeGroup()).getByRole('button', { name: t('serviceOrderClosing.times.typed') }))
    const take = screen.getByRole('button', { name: t('serviceOrderBilling.time.take') })
    await user.click(take)
    expect(await screen.findByText(t('serviceOrderBilling.time.typedMissing'))).toBeInTheDocument()
    expect(backend.calls.some((c) => c.method === 'PUT')).toBe(false)

    await user.type(screen.getByRole('textbox', { name: t('serviceOrderBilling.time.typedLabel') }), '50')
    await user.click(take)
    await waitFor(() => expect(backend.callsTo(/time-to-bill$/, 'PUT')).toHaveLength(1))
    expect(backend.callsTo(/time-to-bill$/, 'PUT')[0].body).toEqual({ choice: 'typed', minutes: '50' })
  })

  /** Two positions, the choices made kept by their position; `hold` answers a PUT late. */
  const twoPositions = (hold: () => Promise<unknown>) => {
    const [first] = billing().times
    let version = 7
    const chosen = new Map<string, NonNullable<BillingRead['times'][number]['chosen']>>()
    const now = () =>
      billing({ version, times: [first, { ...first, positionId: 'pos-2', text: 'Scheiben' }].map((time) => ({ ...time, chosen: chosen.get(time.positionId) ?? null })) })
    const put: FakeRoute = {
      method: 'PUT', match: /\/time-to-bill$/,
      handler: async (request) => {
        await hold()
        const body = request.body as { choice: 'offered' | 'counted' | 'typed'; minutes?: string }
        chosen.set(request.pathname.split('/').at(-2)!, { choice: body.choice, minutes: body.minutes ?? '90.00', chosenAt: '2026-12-01T10:00:00Z', chosenBy: 'user-1' })
        version += 1
        return now()
      },
    }
    return { now, put }
  }
  const typedField = () => screen.getByRole('textbox', { name: t('serviceOrderBilling.time.typedLabel') })

  it('«Wahl öffnen» sets a chosen time aside: one DELETE under If-Match, no new choice, and no pill is pressed', async () => {
    let current = billing({ times: chosenTimes() })
    const backend = renderPage(() => current, [
      { method: 'DELETE', match: /\/positions\/pos-1\/time-to-bill$/, handler: () => (current = billing({ version: 8, stops: [NOT_CHOSEN] })) },
    ])
    const user = userEvent.setup()
    await user.click((await timeGroup()).getByRole('button', { name: 'Wahl öffnen' }))

    await waitFor(() => expect(backend.callsTo(/time-to-bill$/, 'DELETE')).toHaveLength(1))
    expect(backend.callsTo(/time-to-bill$/, 'DELETE')[0].headers.get('If-Match')).toBe('7')
    expect(await (await bar()).findByText('Noch offen: Zeit zu verrechnen bei einer Arbeit.')).toBeInTheDocument()
    for (const pill of (await timeGroup()).getAllByRole('button')) expect(pill).toHaveAttribute('aria-pressed', 'false')
    // Nothing is chosen any more, so there is nothing to open.
    expect(screen.queryByRole('button', { name: 'Wahl öffnen' })).not.toBeInTheDocument()
    expect(backend.callsTo(/time-to-bill$/, 'PUT')).toHaveLength(0)
  })

  // The billing step changed after the choice: 45 min were chosen and are billed, not today's proposal.
  it.each([
    ['counted', 'Angerechnet 45 min', 'Angerechnet 37 min'],
    ['counted_before_fail', 'Vor der Kontrolle 45 min', 'Vor der Kontrolle 15 min'],
    ['offered', 'Angeboten 45 min', 'Angeboten 1 h 30 min'],
  ] as const)('the pressed pill (%s) names the minutes that were chosen, for a reader too', async (choice, chosen, today) => {
    const times = [{
      ...billing().times[0], proposalCountedMinutes: '37.00', countedBeforeFailMinutes: '5.00', proposalCountedBeforeFailMinutes: '15.00',
      chosen: { choice, minutes: '45.00', chosenAt: '2026-12-01T10:00:00Z', chosenBy: 'user-1' },
    }]
    renderPage(billing({ times }))
    const pills = await timeGroup()
    expect(pills.getByRole('button', { name: chosen })).toHaveAttribute('aria-pressed', 'true')
    expect(pills.queryByRole('button', { name: today })).not.toBeInTheDocument()
    cleanup()

    renderPage(billing({ times }), [], doneOrder(), false)
    const row = within(await screen.findByTestId('billing-time-pos-1'))
    expect(row.getByText(chosen)).toBeInTheDocument()
    expect(row.queryByText(today)).not.toBeInTheDocument()
    expect(row.queryByRole('button')).not.toBeInTheDocument()
  })

  it('while one choice is saved every other one waits, disabled, and what was typed elsewhere is taken afterwards', async () => {
    const answers: (() => void)[] = []
    const { now, put } = twoPositions(() => new Promise<void>((resolve) => answers.push(resolve)))
    const backend = renderPage(now, [put])
    const user = userEvent.setup()
    await user.click((await timeGroup('Scheiben')).getByRole('button', { name: 'Andere' }))
    await user.type(typedField(), '50')
    await user.click((await timeGroup()).getByRole('button', { name: 'Angeboten 1 h 30 min' }))
    await waitFor(() => expect(answers).toHaveLength(1))

    for (const pill of (await timeGroup('Scheiben')).getAllByRole('button')) expect(pill).toBeDisabled()
    for (const key of ['serviceOrderBilling.time.take', 'serviceOrderClosing.times.allOffered', 'serviceOrderClosing.times.allCounted']) {
      expect(screen.getByRole('button', { name: t(key) })).toBeDisabled()
    }
    // Enter in the field is no way round it.
    await user.type(typedField(), '{Enter}')
    answers[0]()

    await waitFor(async () => expect((await timeGroup('Scheiben')).getByRole('button', { name: 'Angeboten 1 h 30 min' })).toBeEnabled())
    expect(typedField()).toHaveValue('50')
    await user.click(screen.getByRole('button', { name: t('serviceOrderBilling.time.take') }))
    await waitFor(() => expect(answers).toHaveLength(2))
    answers[1]()
    expect(await (await bar()).findByText('Alles erledigt.')).toBeInTheDocument()
    expect(backend.callsTo(/time-to-bill$/, 'PUT').map((call) => [call.pathname.split('/').at(-2), call.body, call.headers.get('If-Match')])).toEqual([
      ['pos-1', { choice: 'offered' }, '7'],
      ['pos-2', { choice: 'typed', minutes: '50' }, '8'],
    ])
  })

  it.each(['Angeboten 1 h 30 min', 'Alle: angeboten'])('a typed value survives a choice that was not saved (%s)', async (button) => {
    renderPage(billing({ stops: [NOT_CHOSEN] }), [{ method: 'PUT', match: /\/time-to-bill$/, handler: () => status(500, {}) }])
    const user = userEvent.setup()
    await user.click((await timeGroup()).getByRole('button', { name: 'Andere' }))
    await user.type(typedField(), '50')
    await user.click(screen.getByRole('button', { name: button }))
    expect(await within(await card('serviceOrderClosing.times.title')).findByRole('alert')).toBeInTheDocument()
    expect(typedField()).toHaveValue('50')
  })

  it('«Rechnungsbereit» waits until the order is read again after a choice, so no confirmation is swallowed', async () => {
    let current = billing({ stops: [NOT_CHOSEN] })
    let shown = doneOrder()
    let hold = false
    const answers: (() => void)[] = []
    renderPage(
      () => current,
      [
        {
          method: 'PUT', match: /\/time-to-bill$/,
          handler: () => {
            hold = true
            shown = doneOrder({ version: 8 })
            return (current = billing({ version: 8, times: chosenTimes() }))
          },
        },
        { method: 'GET', match: ORDER_PATH, handler: () => (hold ? new Promise((resolve) => answers.push(() => resolve(shown))) : shown) },
      ],
    )
    await userEvent.setup().click((await timeGroup()).getByRole('button', { name: 'Angeboten 1 h 30 min' }))
    await waitFor(() => expect(answers.length).toBeGreaterThan(0))
    expect(await (await bar()).findByText('Alles erledigt.')).toBeInTheDocument()
    expect(await readyButton()).toBeDisabled()
    expect(await readyButton()).toHaveAttribute('data-loading', 'true')
    hold = false
    for (const answer of answers) answer()
    await waitFor(async () => expect(await readyButton()).toBeEnabled())
  })

  it('«Andere» takes no minutes the server refuses: no minus sign, nothing from 100\'000 up', async () => {
    const typed = { choice: 'typed' as const, minutes: '60.00', chosenAt: '2026-12-01T10:00:00Z', chosenBy: 'user-1' }
    const backend = renderPage(billing({ times: [{ ...billing().times[0], chosen: typed }] }), [
      { method: 'DELETE', match: /\/time-to-bill$/, handler: () => billing({ version: 8 }) },
      { method: 'PUT', match: /\/time-to-bill$/, handler: () => billing({ version: 9, times: chosenTimes() }) },
    ])
    const user = userEvent.setup()
    await user.click((await timeGroup()).getByRole('button', { name: 'Andere: 1 h 00 min' }))
    const field = typedField()
    await user.clear(field)
    await user.type(field, '123456')
    expect(field).toHaveValue('12345')
    await user.clear(field)
    await user.type(field, '-5')
    expect(field).toHaveValue('5')
    await user.type(field, '{Enter}')
    await waitFor(() => expect(backend.callsTo(/time-to-bill$/, 'PUT')).toHaveLength(1))
    expect(backend.callsTo(/time-to-bill$/, 'PUT')[0].body).toEqual({ choice: 'typed', minutes: '5' })
  })

  it('«Alle: angerechnet» takes the counted time of every position still open, one after the other', async () => {
    const [first] = billing().times
    const second = { ...first, positionId: 'pos-2', text: 'Scheiben' }
    let version = 7
    const taken = new Set<string>()
    const now = () =>
      billing({
        version,
        times: [first, second].map((time) => ({
          ...time,
          chosen: taken.has(time.positionId) ? { choice: 'counted' as const, minutes: '45.00', chosenAt: '2026-12-01T10:00:00Z', chosenBy: 'user-1' } : null,
        })),
      })
    const backend = renderPage(now, [
      {
        method: 'PUT', match: /\/time-to-bill$/,
        handler: (request) => {
          taken.add(request.pathname.split('/').at(-2)!)
          version += 1
          return now()
        },
      },
    ])
    await userEvent.setup().click(await screen.findByRole('button', { name: t('serviceOrderClosing.times.allCounted') }))

    await waitFor(() => expect(backend.callsTo(/time-to-bill$/, 'PUT')).toHaveLength(2))
    const calls = backend.callsTo(/time-to-bill$/, 'PUT')
    expect(calls.map((c) => c.body)).toEqual([{ choice: 'counted' }, { choice: 'counted' }])
    expect(calls.map((c) => c.headers.get('If-Match'))).toEqual(['7', '8'])
  })

  it('a refused choice is said on its card, in the UI language', async () => {
    renderPage(billing({ stops: [NOT_CHOSEN] }), [
      {
        method: 'PUT', match: /\/time-to-bill$/,
        handler: () => status(409, { error: { code: 'conflict', message: 'x', details: { reason: 'service_order_time_to_bill_nothing_clocked' } } }),
      },
    ])
    await userEvent.setup().click((await timeGroup()).getByRole('button', { name: 'Angerechnet 45 min' }))
    expect(await within(await card('serviceOrderClosing.times.title')).findByText(t('apiRefusal.reasons.service_order_time_to_bill_nothing_clocked'))).toBeInTheDocument()
  })

  it('names who worked on a position, and hints at more counted than offered beside the time', async () => {
    renderPage(
      billing({ stops: [NOT_CHOSEN], warnings: [{ reason: 'service_order_billing_counted_above_offered', message: 'x', jobIds: [], positionIds: ['pos-1'] }] }),
      [{ method: 'GET', match: /\/clocks$/, handler: () => [CLOCK, { ...CLOCK, id: 'clock-2' }] }],
    )
    const row = within(await screen.findByTestId('billing-time-pos-1'))
    expect(await row.findByText('Service · Marco Gerber')).toBeInTheDocument()
    expect(row.getByTestId('billing-time-above-pos-1')).toHaveTextContent(t('serviceOrderClosing.times.above'))
    // Said there, it is not repeated among the hints on top.
    expect(screen.queryByTestId('billing-warnings')).not.toBeInTheDocument()
  })

  it('KAN-1104: names an addition job «Ergänzung n: <name>» beside its time, the plain job by its name', async () => {
    const plain = billing().times[0]
    renderPage(billing({
      times: [plain, { ...plain, positionId: 'pos-2', jobId: 'job-2', text: 'Scheiben', jobName: 'Service', jobAdditionNumber: 1 }],
    }))

    expect(await screen.findByTestId('billing-time-pos-2')).toHaveTextContent(
      t('serviceOrder.addition.title', { number: 1, name: 'Service' }),
    )
    expect(screen.getByTestId('billing-time-pos-1')).toHaveTextContent('Service')
    expect(screen.getByTestId('billing-time-pos-1')).not.toHaveTextContent(t('serviceOrder.addition.title', { number: 1, name: 'Service' }))
  })

  it('the order\'s list of clocks stands here too; a corrected clock asks the review again (decision 81)', async () => {
    const backend = renderPage(billing({ stops: [NOT_CHOSEN] }), [
      { method: 'POST', match: /\/clocks\/clock-1\/corrections$/, handler: () => CLOCK },
      { method: 'GET', match: /\/clocks$/, handler: () => [CLOCK] },
    ], doneOrder({ jobs: order().jobs.map((job) => ({ ...job, positions: [{ ...LABOUR_BY_TIME, state: 'done' }] })) }))
    const user = userEvent.setup()
    const clock = within(await screen.findByTestId('work-time-clock'))
    await user.click(clock.getByRole('button', { name: t('workshop.myTimes.correct') }))
    const dialog = within(await screen.findByRole('dialog'))
    await user.type(dialog.getByRole('textbox', { name: (n) => n.startsWith(t('workshop.correct.reason')) }), 'vergessen')
    const reads = backend.callsTo(BILLING_PATH, 'GET').length
    await user.click(dialog.getByRole('button', { name: t('workshop.correct.submit') }))
    await waitFor(() => expect(backend.callsTo(/\/corrections$/, 'POST')).toHaveLength(1))
    await waitFor(() => expect(backend.callsTo(BILLING_PATH, 'GET').length).toBeGreaterThan(reads))
  })

  it('«Rechnung an» shows name, address, terms and cost ceiling; «Im Auftrag ändern» opens the order\'s «Übersicht»', async () => {
    renderPage(
      billing({
        costCeiling: '800.00',
        invoiceRecipientAddress: { kind: 'domicile', street: 'Bahnhofstrasse', houseNumber: '12', line2: null, postalCode: '8400', locality: 'Winterthur', canton: 'ZH', country: 'CH' },
      }),
    )
    const invoice = within(await card('serviceOrderClosing.invoiceTo.title'))
    expect(invoice.getByTestId('closing-invoice-recipient')).toHaveTextContent('Reto Wyss, Bahnhofstrasse 12, 8400 Winterthur')
    expect(invoice.getByTestId('billing-terms')).toHaveTextContent('Zahlungsbedingungen: 30 Tage netto (aus Betriebsvorgabe)')
    expect(invoice.getByTestId('closing-cost-ceiling')).toHaveTextContent('Kostendach CHF 800.00')
    await userEvent.setup().click(invoice.getByRole('button', { name: t('serviceOrderClosing.changeInOrder') }))
    // The section is open, and the terms are changed there.
    expect(await screen.findByTestId('billing-cost-ceiling')).toBeEnabled()
  })

  it('an invoice recipient without an address says «keine Adresse»', async () => {
    renderPage(billing({ invoiceRecipientAddress: null }))
    expect(await screen.findByTestId('closing-invoice-recipient')).toHaveTextContent('Reto Wyss, keine Adresse')
    expect(screen.getByTestId('closing-cost-ceiling')).toHaveTextContent(t('serviceOrderClosing.invoiceTo.noCostCeiling'))
  })

  it('the way out asks before it discards what was typed, and only then', async () => {
    renderPage(billing({ stops: [NOT_CHOSEN] }))
    const user = userEvent.setup()
    await user.click((await timeGroup()).getByRole('button', { name: t('serviceOrderClosing.times.typed') }))
    await user.type(screen.getByRole('textbox', { name: t('serviceOrderBilling.time.typedLabel') }), '50')
    const exit = (await bar()).getByRole('button', { name: t('serviceOrderClosing.backToOrder') })
    await user.click(exit)
    await user.click(await screen.findByRole('button', { name: t('common.discardQuestion.keep') }))
    expect(screen.getByTestId('order-closing')).toBeInTheDocument()
    await user.click(exit)
    await user.click(await screen.findByRole('button', { name: t('common.discardQuestion.discard') }))
    expect(await screen.findByRole('region', { name: t('serviceOrder.tabs.positions') })).toBeInTheDocument()
  })

  it('a role that may not write reads the page without its actions (ADR-104)', async () => {
    renderPage(billing({ stops: [NOT_CHOSEN] }), [], doneOrder(), false)
    const footer = await bar()
    expect(footer.getAllByRole('button').map((b) => b.textContent)).toEqual([t('serviceOrderClosing.backToOrder')])
    expect(screen.queryByRole('group', { name: t('serviceOrderClosing.times.group', { position: 'Bremsen' }) })).not.toBeInTheDocument()
    expect(screen.getByTestId('billing-time-pos-1')).toHaveTextContent(t('serviceOrderBilling.time.notChosen'))
    expect(screen.queryByRole('button', { name: t('serviceOrderClosing.changeInOrder') })).not.toBeInTheDocument()
  })

  /** «Rechnungsbereit» confirmed and refused for its stops; `stops`: what the review answers from then on. */
  const refusedFor = async (stops: BillingRead['stops']) => {
    let current = billing({ times: chosenTimes() })
    const backend = renderPage(() => current, [
      {
        method: 'POST', match: /\/ready-for-billing$/,
        handler: () => {
          current = billing({ times: chosenTimes(), stops })
          return status(409, { error: { code: 'conflict', message: 'x', details: { reason: 'service_order_not_ready_for_billing', stops: [] } } })
        },
      },
    ])
    const user = userEvent.setup()
    await user.click(await readyButton())
    await user.click(within(await screen.findByRole('dialog')).getByRole('button', { name: t('serviceOrderBilling.confirm.submit') }))
    await waitFor(() => expect(backend.callsTo(/\/ready-for-billing$/, 'POST')).toHaveLength(1))
  }
  // Pinned as written: it names this page, not the former tab.
  const NOT_READY = 'Der Auftrag ist noch nicht rechnungsbereit. Was fehlt, steht auf der Seite «Abschluss».'

  it('KAN-1333: refused for a stop that came up since: it stands in the one red box, which takes the focus, and in the bar', async () => {
    await refusedFor([{ reason: 'service_order_billing_clock_running', message: 'x', jobIds: [], positionIds: [] }])
    const stops = await screen.findByTestId('billing-stops')
    expect(within(stops).getByText(t('serviceOrderBilling.reasons.service_order_billing_clock_running'))).toBeInTheDocument()
    await waitFor(() => expect(stops).toHaveFocus())
    expect(await (await bar()).findByText('Noch offen: laufende Stempeluhr.')).toBeInTheDocument()
    expect(screen.queryByText(NOT_READY)).not.toBeInTheDocument()
  })

  it('KAN-1333: refused for a stop one of the page\'s cards settles: that card takes the focus, no red box says so again', async () => {
    await refusedFor([{ reason: 'service_order_billing_check_open', message: 'x', jobIds: [], positionIds: ['pos-1'] }])
    await waitFor(async () => expect(await card('serviceOrder.qualityCheck.title')).toHaveFocus())
    expect(screen.queryByTestId('billing-stops')).not.toBeInTheDocument()
    expect(screen.queryByText(NOT_READY)).not.toBeInTheDocument()
  })

  it('KAN-1333: the point settled on this page afterwards: the refusal does not come up again beside «Alles erledigt.»', async () => {
    let current = billing({ times: chosenTimes() })
    let shown = doneOrder()
    renderPage(
      () => current,
      [
        {
          method: 'POST', match: /\/ready-for-billing$/,
          handler: () => {
            current = billing({ times: chosenTimes(), stops: [{ reason: 'service_order_billing_check_open', message: 'x', jobIds: [], positionIds: ['pos-1'] }] })
            shown = doneOrder({ qualityCheckRefusal: null })
            return status(409, { error: { code: 'conflict', message: 'x', details: { reason: 'service_order_not_ready_for_billing', stops: [] } } })
          },
        },
        {
          method: 'POST', match: /\/quality-checks$/,
          handler: () => {
            current = billing({ version: 8, times: chosenTimes() })
            return (shown = doneOrder({ version: 8 }))
          },
        },
      ],
      () => shown,
    )
    const user = userEvent.setup()
    await user.click(await readyButton())
    await user.click(within(await screen.findByRole('dialog')).getByRole('button', { name: t('serviceOrderBilling.confirm.submit') }))
    const check = await card('serviceOrder.qualityCheck.title')
    await waitFor(() => expect(check).toHaveFocus())

    await user.click(await within(check).findByRole('button', { name: t('serviceOrder.qualityCheck.passed') }))
    await user.click(within(check).getByTestId('quality-check-save'))

    expect(await (await bar()).findByText(t('serviceOrderClosing.bar.ready'))).toBeInTheDocument()
    expect(screen.queryByText(NOT_READY)).not.toBeInTheDocument()
  })

  it('KAN-1333: refused, but the stops are gone on the fresh read: the refusal is said, never silence', async () => {
    await refusedFor([])
    expect(await screen.findByText(NOT_READY)).toBeInTheDocument()
  })

  it('confirms once, naming the warnings, and then shows the package as it was made', async () => {
    let shown = doneOrder()
    const ready = billing({
      version: 9,
      readyForBilling: true,
      packageVersions: [VERSIONS[0]],
      package: {
        packageId: 'pkg-1', version: 1, payer: 'customer', madeAt: '2026-12-01T10:00:00Z', madeBy: 'user-1',
        invoiceRecipientContactId: 'contact-1', invoiceRecipientLabel: 'Muster AG',
        lines: [{ positionId: 'pos-1', kind: 'labour_time', text: 'Bremsen', minutes: '45.00', net: '112.50' }],
        vatLines: [{ rate: '8.10', net: '112.50', vat: '9.11' }], net: '112.50', vat: '9.11', total: '121.61',
        rounding: '-0.01', roundedTotal: '121.60', paymentTerms: 'on_delivery', paymentTermsDays: null,
        paymentTermsSource: 'credit_block',
        contentsRecorded: false, workDate: null, invoiceRecipientAddressKind: null, invoiceRecipientAddress: null,
        vehicleId: null, vehicleVin: null, vehiclePlate: null, vehiclePlateRecorded: false, vehicleMileage: null,
      },
    })
    let current = billing({ times: chosenTimes(), warnings: [{ reason: 'service_order_billing_above_cost_ceiling', message: 'x', jobIds: [], positionIds: [] }] })
    const backend = renderPage(
      () => current,
      [{ method: 'POST', match: /\/ready-for-billing$/, handler: () => { shown = readyOrder(); return (current = ready) } }],
      () => shown,
    )
    const user = userEvent.setup()

    await user.click(await readyButton())
    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByText(t('serviceOrderBilling.reasons.service_order_billing_above_cost_ceiling'))).toBeInTheDocument()
    await user.click(within(dialog).getByRole('button', { name: t('serviceOrderBilling.confirm.submit') }))

    await waitFor(() => expect(backend.calls.some((c) => c.method === 'POST')).toBe(true))
    expect(backend.calls.find((c) => c.method === 'POST')!.headers.get('If-Match')).toBe('7')
    expect(await screen.findByTestId('billing-ready')).toBeInTheDocument()
    // KAN-902: when it was made, on the Betrieb's clock (10:00Z is 11:00 in Zurich), whatever the browser's zone.
    expect(screen.getByTestId('billing-ready')).toHaveTextContent('Version 1 gespeichert: 01.12.2026 11:00, Sandra Keller.')
    expect(screen.getByTestId('billing-total')).toHaveTextContent('121.60')
    expect(screen.getByTestId('billing-terms')).toHaveTextContent(t('serviceOrderBilling.terms.codes.on_delivery'))
    // The points are gone; the bar's one act is the handover now.
    expect(screen.queryByRole('region', { name: t('serviceOrderClosing.times.title') })).not.toBeInTheDocument()
    expect((await bar()).getByRole('button', { name: t('serviceOrder.handover.title') })).toHaveAttribute('data-ready', 'true')
  })

  // KAN-964 (ruling 207, check 53): «Rechnungsbereit zurücknehmen» and the package's versions.
  const PACKAGE = {
    packageId: 'pkg-2', version: 2, payer: 'customer', madeAt: '2026-12-02T10:00:00Z', madeBy: 'user-1',
    invoiceRecipientContactId: 'contact-1', invoiceRecipientLabel: 'Muster AG',
    lines: [{ positionId: 'pos-1', kind: 'labour_time', text: 'Bremsen', minutes: '45.00', net: '112.50' }],
    vatLines: [{ rate: '8.10', net: '112.50', vat: '9.11' }], net: '112.50', vat: '9.11', total: '121.61',
    rounding: '-0.01', roundedTotal: '121.60', paymentTerms: null, paymentTermsDays: 30,
    paymentTermsSource: 'dealership_default' as const,
    contentsRecorded: true, workDate: '2026-12-01', invoiceRecipientAddressKind: 'billing' as const,
    invoiceRecipientAddress: { kind: 'billing' as const, street: 'Buchhaltungsweg', houseNumber: '7', line2: null,
      postalCode: '3011', locality: 'Bern', canton: 'BE', country: 'CH' },
    vehicleId: 'vehicle-1', vehicleVin: 'WVWZZZ1KZAW000001', vehiclePlate: 'ZH 123456', vehiclePlateRecorded: true, vehicleMileage: 42000,
  }
  // Version 1 was made before KAN-964 criterion 7: its contents were not recorded.
  const NOT_RECORDED = { workDate: null, invoiceRecipientLabel: 'Muster AG', invoiceRecipientAddressKind: null,
    invoiceRecipientAddress: null, vehicleVin: null, vehiclePlate: null, vehiclePlateRecorded: false, vehicleMileage: null }
  const RECORDED = { workDate: '2026-12-01', invoiceRecipientLabel: 'Muster AG', invoiceRecipientAddressKind: 'billing' as const,
    invoiceRecipientAddress: PACKAGE.invoiceRecipientAddress, vehicleVin: 'WVWZZZ1KZAW000001', vehiclePlate: 'ZH 123456', vehiclePlateRecorded: true,
    vehicleMileage: 42000 }
  const VERSIONS = [
    { packageId: 'pkg-1', version: 1, madeAt: '2026-12-01T10:00:00Z', madeByLabel: 'Sandra Keller', roundedTotal: '98.30',
      invoiced: false, takenBack: { reason: 'Wischerblätter dazu', takenBackAt: '2026-12-01T15:00:00Z', takenBackByLabel: 'Sandra Keller' },
      ...NOT_RECORDED },
    { packageId: 'pkg-2', version: 2, madeAt: '2026-12-02T10:00:00Z', madeByLabel: 'Sandra Keller', roundedTotal: '121.60',
      invoiced: false, takenBack: null, ...RECORDED },
  ]

  it('KAN-964 criterion 7: a version shows the date of the work, the address it kept and the car', async () => {
    renderPage(billing({ version: 9, readyForBilling: true, package: PACKAGE, packageVersions: VERSIONS }), [], readyOrder())

    const versions = await screen.findAllByTestId('billing-version')
    expect(within(versions[0]).getByTestId('billing-version-not-recorded')).toHaveTextContent(
      t('serviceOrderBilling.versions.notRecorded'))
    const kept = within(versions[1]).getByTestId('billing-version-contents')
    expect(kept).toHaveTextContent(t('serviceOrderBilling.versions.workDate', { date: '01.12.2026' }))
    expect(kept).toHaveTextContent('Muster AG, Buchhaltungsweg 7, 3011 Bern')
    expect(kept).toHaveTextContent(t('serviceOrderBilling.versions.addressKind.billing'))
    expect(kept).toHaveTextContent('WVWZZZ1KZAW000001')
    expect(kept).toHaveTextContent('ZH 123456')
    expect(kept).toHaveTextContent("42'000 km")
  })

  it('KAN-964 D4: a version made before the plate was asked says «nicht festgehalten», not «ohne Kontrollschild»', async () => {
    const before = { ...VERSIONS[1], vehiclePlate: null, vehiclePlateRecorded: false }
    renderPage(billing({ version: 9, readyForBilling: true, package: PACKAGE, packageVersions: [before] }), [], readyOrder())

    const kept = await screen.findByTestId('billing-version-contents')
    expect(kept).toHaveTextContent(t('serviceOrderBilling.versions.plateNotRecorded'))
    expect(kept).not.toHaveTextContent(t('serviceOrderBilling.versions.noPlate'))
  })

  it('KAN-964 criterion 7 (D2 = A): a version kept without an address says «keine Adresse»', async () => {
    const none = { ...VERSIONS[1], invoiceRecipientAddressKind: 'none' as const, invoiceRecipientAddress: null, vehiclePlate: null }
    renderPage(billing({ version: 9, readyForBilling: true, package: PACKAGE, packageVersions: [none] }), [], readyOrder())

    const kept = await screen.findByTestId('billing-version-contents')
    expect(kept).toHaveTextContent(t('serviceOrderBilling.versions.noAddress'))
    expect(kept).toHaveTextContent(t('serviceOrderBilling.versions.noPlate'))
  })

  it('KAN-1364: an article line of the package shows its quantity and unit, and a line of an addition names its job', async () => {
    const lines = [
      { positionId: 'pos-1', jobId: 'job-1', jobName: 'Service', jobAdditionNumber: null, kind: 'labour_time',
        text: 'Bremsen', minutes: '60.00', quantity: '1.00', unit: 'hours', net: '150.00' },
      { positionId: 'pos-2', jobId: 'job-1', jobName: 'Service', jobAdditionNumber: null, kind: 'article',
        text: 'Wischerblatt-Set 97987203069', minutes: null, quantity: '2', unit: 'Stück', net: '60.00' },
      { positionId: 'pos-3', jobId: 'job-2', jobName: 'Wischer', jobAdditionNumber: 1, kind: 'article',
        text: 'Wischerblatt-Set 97987203069', minutes: null, quantity: '1', unit: 'Stück', net: '30.00' },
    ]
    renderPage(billing({ version: 9, readyForBilling: true, package: { ...PACKAGE, lines }, packageVersions: VERSIONS }), [], readyOrder())

    const shown = await screen.findAllByTestId('billing-package-line')
    expect(shown).toHaveLength(3)
    expect(shown[0]).toHaveTextContent(`Bremsen · ${formatBillMinutes(t, '60.00')}`)
    expect(shown[1]).toHaveTextContent('Wischerblatt-Set 97987203069 · 2 Stück')
    expect(shown[1]).toHaveTextContent('60.00')
    expect(shown[2]).toHaveTextContent('Wischerblatt-Set 97987203069 · 1 Stück')
    expect(shown[2]).toHaveTextContent('30.00')
    // Two jobs in the package: each line names its job, the addition as «Ergänzung 1: …».
    expect(within(shown[1]).getByTestId('billing-package-line-job')).toHaveTextContent('Service')
    expect(within(shown[2]).getByTestId('billing-package-line-job')).toHaveTextContent(
      t('serviceOrder.addition.title', { number: 1, name: 'Wischer' }))
  })

  it('KAN-1364: a package of one job names no job; a line kept without a quantity shows its text alone', async () => {
    const lines = [{ positionId: 'pos-2', jobId: 'job-1', jobName: 'Service', jobAdditionNumber: null, kind: 'article',
      text: 'Öl', minutes: null, quantity: null, unit: null, net: '20.00' }]
    renderPage(billing({ version: 9, readyForBilling: true, package: { ...PACKAGE, lines }, packageVersions: VERSIONS }), [], readyOrder())

    const [line] = await screen.findAllByTestId('billing-package-line')
    expect(line).toHaveTextContent(/^Öl/)
    expect(line).not.toHaveTextContent('·')
    expect(screen.queryByTestId('billing-package-line-job')).not.toBeInTheDocument()
  })

  it('KAN-964: lists every version, the one taken back with who, when and why', async () => {
    renderPage(billing({ version: 9, readyForBilling: true, package: PACKAGE, packageVersions: VERSIONS }), [], readyOrder())

    const versions = await screen.findAllByTestId('billing-version')
    expect(versions).toHaveLength(2)
    expect(versions[0]).toHaveTextContent(t('serviceOrderBilling.versions.version', { version: 1 }))
    expect(versions[0]).toHaveTextContent(t('serviceOrderBilling.versions.takenBackBadge'))
    expect(within(versions[0]).getByTestId('billing-version-taken-back')).toHaveTextContent('Wischerblätter dazu')
    expect(within(versions[0]).getByTestId('billing-version-taken-back')).toHaveTextContent('01.12.2026 16:00')
    expect(versions[1]).not.toHaveTextContent(t('serviceOrderBilling.versions.takenBackBadge'))
    expect(screen.getByTestId('billing-ready')).toHaveTextContent('Version 2 gespeichert')
  })

  /** The reason's field and the button, once «Rechnungsbereit zurücknehmen» is folded open. */
  const openTakeBack = async (user: ReturnType<typeof userEvent.setup>) => {
    const fold = await screen.findByRole('button', { name: t('serviceOrderBilling.takeBack.button') })
    expect(fold).toHaveAttribute('aria-expanded', 'false')
    await user.click(fold)
    const form = within(screen.getByTestId('billing-take-back-form'))
    return {
      form,
      reason: form.getByRole('textbox', { name: (n) => n.startsWith(t('serviceOrderBilling.takeBack.reason')) }),
      submit: form.getByRole('button', { name: t('serviceOrderBilling.takeBack.submit') }),
    }
  }

  it('KAN-964: «Rechnungsbereit zurücknehmen» asks for the reason beside its field, then sends it under If-Match', async () => {
    let shown = readyOrder()
    let current = billing({ version: 9, readyForBilling: true, package: PACKAGE, packageVersions: VERSIONS.slice(1) })
    const backend = renderPage(
      () => current,
      [{
        method: 'POST', match: /\/ready-for-billing\/take-back$/,
        handler: () => {
          shown = doneOrder({ version: 10 })
          const taken = { reason: 'Falscher Ansatz', takenBackAt: '2026-12-02T11:00:00Z', takenBackByLabel: 'Sandra Keller' }
          return (current = billing({ version: 10, times: chosenTimes(), packageVersions: [{ ...VERSIONS[1], takenBack: taken }] }))
        },
      }],
      () => shown,
    )
    const user = userEvent.setup()

    const { form, reason, submit } = await openTakeBack(user)
    await user.click(submit)
    expect(await form.findByText(t('serviceOrderBilling.takeBack.reasonMissing'))).toBeInTheDocument()
    expect(backend.callsTo(/\/take-back$/, 'POST')).toHaveLength(0)

    await user.type(reason, 'Falscher Ansatz')
    await user.click(submit)

    await waitFor(() => expect(backend.callsTo(/\/take-back$/, 'POST')).toHaveLength(1))
    const [call] = backend.callsTo(/\/take-back$/, 'POST')
    expect(call.body).toEqual({ reason: 'Falscher Ansatz' })
    expect(call.headers.get('If-Match')).toBe('9')
    // Open again: the page says what was taken back, and «Rechnungsbereit» is offered.
    expect(await screen.findByTestId('billing-taken-back')).toHaveTextContent(
      'Rechnungsbereit zurückgenommen: Falscher Ansatz. Version 2 bleibt im Verlauf; die nächste wird Version 3.',
    )
    expect(await readyButton()).toBeInTheDocument()
  })

  it('KAN-964: a refusal once Finance invoiced the version names the credit note', async () => {
    renderPage(
      billing({ version: 9, readyForBilling: true, package: PACKAGE, packageVersions: VERSIONS.slice(1) }),
      [{
        method: 'POST', match: /\/ready-for-billing\/take-back$/,
        handler: () => status(409, { error: { code: 'conflict', message: 'x', details: { reason: 'service_order_billing_invoiced', version: 2 } } }),
      }],
      readyOrder(),
    )
    const user = userEvent.setup()
    const { form, reason, submit } = await openTakeBack(user)
    await user.type(reason, 'Zu spät')
    await user.click(submit)
    expect(await form.findByText(t('apiRefusal.reasons.service_order_billing_invoiced', { version: '2' }))).toBeInTheDocument()
  })

  it('«Fahrzeug übergeben» in the bar opens today\'s handover (D12)', async () => {
    renderPage(billing({ version: 9, readyForBilling: true, package: PACKAGE, packageVersions: VERSIONS.slice(1) }), [], readyOrder())
    const main = (await bar()).getByRole('button', { name: t('serviceOrder.handover.title') })
    expect(filled()).toEqual([main])
    await userEvent.setup().click(main)
    expect(within(await screen.findByRole('dialog')).getByRole('button', { name: t('serviceOrder.handover.submit') })).toBeInTheDocument()
  })

  it('handed over: who took the car, when and at which mileage; the bar has only its way out', async () => {
    const left: StayRead = {
      ...HERE, departedAt: '2026-12-02T15:05:00Z', departureKind: 'handover', takenByKind: 'contact', takenByName: 'Reto Wyss', departureMileage: 63120,
    }
    renderPage(
      billing({ version: 9, readyForBilling: true, package: PACKAGE, packageVersions: VERSIONS.slice(1) }), [],
      readyOrder({ stay: left, workshopStatus: 'handed_over' }),
    )
    expect(await screen.findByTestId('closing-handed-over')).toHaveTextContent("Übergeben an Reto Wyss, 02.12.2026 16:05, 63'120 km")
    expect((await bar()).getAllByRole('button').map((b) => b.textContent)).toEqual([t('serviceOrderClosing.backToOrder')])
    // The package can still be taken back (KAN-964): a handover that happened stays.
    expect(screen.getByRole('button', { name: t('serviceOrderBilling.takeBack.button') })).toBeInTheDocument()
  })

  it('a cancelled order: the page says so, keeps the versions and offers nothing', async () => {
    renderPage(billing({ packageVersions: VERSIONS.slice(0, 1) }), [], doneOrder({ state: 'cancelled' }))
    expect(await screen.findByTestId('cancellation')).toBeInTheDocument()
    expect((await bar()).getAllByRole('button')).toHaveLength(1)
    expect(screen.queryByTestId('billing-time-pos-1')).not.toBeInTheDocument()
    expect(screen.getAllByTestId('billing-version')).toHaveLength(1)
  })

  it('says the terms of a credit block with their source', async () => {
    renderPage(billing({ paymentTerms: { code: 'on_delivery', days: null, source: 'credit_block', locked: true, contactCode: 'net_30', orderCode: null } }))
    expect(await screen.findByTestId('billing-terms')).toHaveTextContent('Zahlungsbedingungen: Bei Abholung (Kreditsperre)')
  })
})

// KAN-1234: a duration is one value: it never wraps; the note after a failed check wraps between its
// words, in the body font, with its own duration kept whole.
describe('«Zeit zu verrechnen» keeps every duration on one line (KAN-1234)', () => {
  it('renders the offered, counted and before-fail times as unbreakable durations, and offers the time before the check', async () => {
    renderPage(
      billing({
        times: [{ ...billing().times[0], countedBeforeFailMinutes: '5.00', proposalCountedBeforeFailMinutes: '15.00' }],
      }),
    )
    const row = await screen.findByTestId('billing-time-pos-1')
    const durationOf = (scope: HTMLElement, text: string) => {
      const el = within(scope).getByText(text, { selector: 'span' })
      expect(el).toHaveStyle({ whiteSpace: 'nowrap' })
    }
    durationOf(row, formatBillMinutes(t, '90.00'))
    durationOf(row, formatBillMinutes(t, '37.00'))
    const note = within(row).getByTestId('billing-time-before-fail-pos-1')
    expect(note).toHaveTextContent(t('serviceOrderBilling.time.beforeFail', { time: formatBillMinutes(t, '5.00') }).replace(/<\/?duration>/g, ''))
    expect(note.getAttribute('style') ?? '').not.toContain('white-space')
    durationOf(note, formatBillMinutes(t, '5.00'))
    expect((await timeGroup()).getByRole('button', { name: 'Vor der Kontrolle 15 min' })).toBeInTheDocument()
  })

  // KAN-1365: the page says that something is coming while the billing loads, never an empty one.
  it('shows the loader while the billing loads, and no act of its own yet', async () => {
    let answer: (value: BillingRead) => void = () => {}
    const pending = new Promise<BillingRead>((resolve) => {
      answer = resolve
    })
    renderPage(billing(), [{ method: 'GET', match: BILLING_PATH, handler: () => pending }])
    expect(await screen.findByRole('heading', { name: /^Abschluss/ })).toBeInTheDocument()
    expect(document.querySelector('.mantine-Loader-root')).not.toBeNull()
    expect(screen.queryByTestId('order-closing')).toBeNull()
    expect(filled()).toHaveLength(0)

    answer(billing())
    expect(await screen.findByTestId('order-closing')).toBeInTheDocument()
    await waitFor(() => expect(document.querySelector('.mantine-Loader-root')).toBeNull())
  })
})
