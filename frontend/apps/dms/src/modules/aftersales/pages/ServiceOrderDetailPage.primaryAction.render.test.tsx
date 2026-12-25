// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { ALL_ENTITLEMENTS, ALL_GATED_CAPABILITIES, installFakeBackend, status, type FakeRoute } from '../../../test/fakeBackend'
import type { BillingRead, ServiceOrderRead, StayRead } from '../../../api/types'
import { ServiceOrderDetailPage } from './ServiceOrderDetailPage'
import { HISTORY, LABOUR_BY_TIME, ORDER_ID, order } from '../test/serviceOrderFixtures'

// KAN-950 (E2E 2026-12-03): «Antwort erfassen» was the primary action on an order with nothing to
// answer. An open order with no group that can take an answer (none, or every one stopped) leads
// with «Gruppe hinzufügen»; a group without a position can take one (check 150).

const t = (key: string, options?: Record<string, unknown>) => i18n.t(key, options)

const CLOCKS: FakeRoute[] = [{ method: 'GET', match: /\/clocks$/, handler: () => [] }]

function install(current: ServiceOrderRead, billing?: BillingRead | (() => unknown), extra: FakeRoute[] = []) {
  return installFakeBackend([
    ...extra,
    ...(billing ? [{ method: 'GET' as const, match: new RegExp(`^/service-orders/${ORDER_ID}/billing$`), handler: typeof billing === 'function' ? billing : () => billing }] : []),
    {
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
    },
    { method: 'GET', match: new RegExp(`^/service-orders/${ORDER_ID}$`), handler: () => current },
    { method: 'GET', match: /\/history$/, handler: () => HISTORY },
    { match: /^\/contacts\/advisor-options$/, handler: () => ({ items: [] }) },
  ])
}

// KAN-1173: the header's «Rechnungsbereit» tests run under StrictMode too, as the dev build does
// (`main.tsx`): its double mount must not drop the press.
function renderPage(strictMode = false) {
  renderWithProviders(
    <Routes>
      <Route path="/aftersales/orders/:id" element={<ServiceOrderDetailPage />} />
    </Routes>,
    { route: `/aftersales/orders/${ORDER_ID}`, strictMode },
  )
}

// The order's title: its number stands in the section «Annahme» too.
const loaded = () => screen.findByText('Mercedes-Benz GLC · W1KBMRB80MN6DTN3X · Reto Wyss')

// The header's primary is the one filled button (DetailHeader: primary «filled», alternative «default»).
const isPrimary = (b: HTMLElement) => b.getAttribute('data-variant') === 'filled'

describe('KAN-950: the order page leads with the step the order is at', () => {
  it('an order without a group leads with «Gruppe hinzufügen», which opens the group dialog', async () => {
    const user = userEvent.setup()
    install(order({ jobs: [] }))
    renderPage()

    await loaded()
    const buttons = screen.queryAllByRole('button', { name: t('serviceOrder.actions.recordAnswer') })
    // «Antwort erfassen» is no longer a button of its own in the header (the overflow keeps the row menu).
    expect(buttons.filter(isPrimary)).toHaveLength(0)
    const primary = screen.getAllByRole('button', { name: t('serviceOrder.actions.addJob') }).find(isPrimary)
    expect(primary).toBeDefined()
    await user.click(primary as HTMLElement)
    expect(await screen.findByRole('textbox', { name: (n) => n.startsWith(t('serviceOrder.jobs.dialog.name')) })).toBeInTheDocument()
  })

  it('an order whose every group is stopped leads with «Gruppe hinzufügen» too (D8 lists no stopped group)', async () => {
    install(order({ jobs: order().jobs.map((job) => ({ ...job, stopped: true })) }))
    renderPage()

    await loaded()
    expect(screen.queryAllByRole('button', { name: t('serviceOrder.actions.recordAnswer') }).filter(isPrimary)).toHaveLength(0)
    expect(screen.getAllByRole('button', { name: t('serviceOrder.actions.addJob') }).filter(isPrimary)).toHaveLength(1)
  })

  it('a group without a position can take an answer (check 150): «Antwort erfassen» leads, enabled', async () => {
    // KAN-1173: «Antwort erfassen» leads while a group waits for the answer.
    install(order({ waitingForAnswer: true, jobs: order().jobs.map((job) => ({ ...job, positions: [] })) }))
    renderPage()

    await loaded()
    const answer = screen.getAllByRole('button', { name: t('serviceOrder.actions.recordAnswer') }).find(isPrimary)
    expect(answer).toBeEnabled()
  })

  it('an order with a position waiting for the answer leads with «Antwort erfassen», enabled', async () => {
    install(order({ waitingForAnswer: true }))
    renderPage()

    await loaded()
    const answer = screen.getAllByRole('button', { name: t('serviceOrder.actions.recordAnswer') }).find(isPrimary)
    expect(answer).toBeEnabled()
  })
})

// KAN-1136 (ADR-061): the overflow carries the row menu; with no group that can take an answer,
// «Antwort erfassen» there is disabled with the reason D8 would have opened on.
describe('KAN-1136: the overflow does not open D8 on a dead end', () => {
  const recordAnswer = (n: string) => n.startsWith(t('serviceOrder.actions.recordAnswer'))

  it('every group stopped: «Antwort erfassen» is disabled with «Keine Gruppe kann eine Antwort erhalten»', async () => {
    const user = userEvent.setup()
    install(order({ jobs: order().jobs.map((job) => ({ ...job, stopped: true })) }))
    renderPage()

    await loaded()
    await user.click(screen.getByRole('button', { name: t('common.moreActions') }))
    expect(await screen.findByRole('menuitem', { name: recordAnswer })).toBeDisabled()
    expect(screen.getByText(t('serviceOrder.answer.noJobs'))).toBeInTheDocument()
  })

  it('a group that can take an answer: the overflow entry is enabled', async () => {
    const user = userEvent.setup()
    install(order())
    renderPage()

    await loaded()
    await user.click(screen.getByRole('button', { name: t('common.moreActions') }))
    expect(await screen.findByRole('menuitem', { name: recordAnswer })).toBeEnabled()
    expect(screen.queryByText(t('serviceOrder.answer.noJobs'))).not.toBeInTheDocument()
  })
})

const HERE: StayRead = {
  id: 'stay-1', arrivedAt: '2026-11-27T07:30:00Z', arrivedBy: 'user-1', arrivedByLabel: 'Sandra Keller', arrivalChannel: 'desk',
  arrivalMileage: 63100, previousMileage: 63000, mileageBelowPrevious: false, keyTag: null, parkingPlace: null, remark: null,
  departedAt: null, orders: [{ id: ORDER_ID, orderNumber: 'WA-2026-0406', state: 'accepted' }],
}
const LEFT: StayRead = { ...HERE, departedAt: '2026-11-27T17:00:00Z', departureKind: 'handover', takenByKind: 'contact', takenByName: 'Reto Wyss' }
const BILLING: BillingRead = {
  orderId: ORDER_ID, version: 1, readyForBilling: false, stops: [], warnings: [], stepMinutes: 15,
  times: [
    {
      positionId: LABOUR_BY_TIME.id, jobId: 'job-1', jobName: 'Jahresservice Flotte', jobAdditionNumber: null, text: LABOUR_BY_TIME.text,
      offeredMinutes: '45', countedMinutes: '40', countedBeforeFailMinutes: null, proposalCountedMinutes: '45', proposalCountedBeforeFailMinutes: null, chosen: null, done: true, timeUnit: 'work_units',
    },
  ],
  totals: { net: '434.85', vatLines: [{ rate: '8.10', net: '434.85', vat: '35.22' }], vat: '35.22', total: '470.07', rounding: '-0.02', roundedTotal: '470.05' },
  costCeiling: null,
  paymentTerms: { code: null, days: 30, source: 'dealership_default', locked: false, contactCode: null, orderCode: null },
  package: null,
  packageVersions: [],
}
const draftJobs = () => order().jobs.map((job) => ({ ...job, answerState: 'draft' as const }))

const filled = () => screen.getAllByRole('button').filter(isPrimary)
const header = () => document.querySelector('[data-record-header]') as HTMLElement
const headerButtons = () => within(header()).getAllByRole('button').filter((b) => b.textContent !== '')
const press = async (name: string) => {
  await loaded()
  await userEvent.setup().click(within(header()).getByRole('button', { name }))
}

// KAN-1173 (Anto, 2026-12-19, option A), KAN-1266 criterion 2: the filled button is the step that is
// due, in every state of the order the one filled button of the page, never disabled; every other
// step button in a section is outlined. None while the work runs, and none when nothing is left.
describe('KAN-1266: the header\'s button and the page\'s one filled button, per state', () => {
  const STATES: [string, ServiceOrderRead, string | null, string[]][] = [
    ['a new order without a group', order({ jobs: [] }), 'serviceOrder.actions.addJob', ['serviceOrder.arrival.title']],
    ['the groups are drafts', order({ jobs: draftJobs() }), 'serviceOrder.actions.recordAnswer', ['serviceOrder.arrival.title']],
    ['a group waits for the answer', order({ waitingForAnswer: true }), 'serviceOrder.actions.recordAnswer', ['serviceOrder.arrival.title']],
    ['an answer waits, the car is here', order({ waitingForAnswer: true, stay: HERE, workshopStatus: 'car_here' }), 'serviceOrder.actions.recordAnswer', []],
    ['an answer waits though a check is due', order({ waitingForAnswer: true, stay: HERE, qualityCheckRefusal: null }), 'serviceOrder.actions.recordAnswer', []],
    ['every answer in, the car not here', order(), 'serviceOrder.arrival.title', []],
    ['the car is here, the work not begun', order({ stay: HERE, workshopStatus: 'car_here' }), null, []],
    ['the work runs', order({ stay: HERE, workshopStatus: 'in_work' }), null, []],
    ['a failed check', order({ stay: HERE, workshopStatus: 'in_work', qualityCheckFailed: true }), null, []],
    ['the work is done, a check is due', order({ stay: HERE, workshopStatus: 'work_done', qualityCheckRefusal: null }), 'serviceOrder.qualityCheck.title', []],
    ['the check passed', order({ stay: HERE, workshopStatus: 'checked', qualityCheckRefusal: 'service_order_check_passed_holds' }), 'serviceOrderBilling.confirm.button', []],
    ['ready for billing', order({ state: 'ready_for_billing', stay: HERE, workshopStatus: 'ready_for_pickup' }), 'serviceOrder.handover.title', []],
    ['handed over', order({ state: 'ready_for_billing', stay: LEFT, workshopStatus: 'handed_over' }), null, []],
    ['cancelled', order({ state: 'cancelled' }), null, []],
    ['cancelled, the car still here', order({ state: 'cancelled', stay: HERE, carStillHere: true, workshopStatus: 'car_here' }), 'serviceOrder.carLeaves.action', []],
  ]

  it.each(STATES)('%s', async (_state, current, due, beside) => {
    install(current, BILLING, CLOCKS)
    renderPage()
    await loaded()
    // Every section open, so every step button the page can show is on screen.
    for (const fold of screen.queryAllByRole('button', { expanded: false }).filter((b) => b.closest('section'))) await userEvent.setup().click(fold)
    expect(await screen.findByTestId('billing-tab')).toBeInTheDocument()
    expect(await screen.findByTestId('work-time-tab')).toBeInTheDocument()

    expect(filled().map((b) => b.textContent)).toEqual(due ? [t(due)] : [])
    expect(headerButtons().map((b) => b.textContent)).toEqual([...beside.map((key) => t(key)), ...(due ? [t(due)] : [])])
    for (const button of headerButtons()) expect(button).toBeEnabled()
  })

  it('«Qualitätskontrolle» opens D10', async () => {
    install(order({ stay: HERE, qualityCheckRefusal: null }))
    renderPage()
    await press(t('serviceOrder.qualityCheck.title'))
    expect(await screen.findByRole('dialog')).toBeInTheDocument()
  })

  it('«Fahrzeug geht: festhalten» opens its dialog on a cancelled order whose car is still here', async () => {
    install(order({ state: 'cancelled', stay: HERE, carStillHere: true, workshopStatus: 'car_here' }))
    renderPage()
    await press(t('serviceOrder.carLeaves.action'))
    expect(await screen.findByRole('dialog')).toHaveTextContent(t('serviceOrder.carLeaves.intro'))
  })
})

describe('KAN-1173: the header\'s «Rechnungsbereit» runs the button of the section «Verrechnung»', () => {
  const passed = () => order({ stay: HERE, qualityCheckRefusal: 'service_order_check_passed_holds' })

  it('asks to confirm, once: with the question closed, none opens by itself', async () => {
    const user = userEvent.setup()
    install(passed(), BILLING)
    renderPage(true)

    await press(t('serviceOrderBilling.confirm.button'))
    expect(await screen.findByText(t('serviceOrderBilling.confirm.title'))).toBeInTheDocument()
    await user.click(await screen.findByRole('button', { name: t('common.cancel') }))
    await waitFor(() => expect(screen.queryByText(t('serviceOrderBilling.confirm.title'))).not.toBeInTheDocument())
    expect(screen.getByTestId('billing-tab')).toBeInTheDocument()
  })

  it('with a stop open it is sent at once, as the section\'s button is (KAN-847)', async () => {
    const backend = install(
      order({ stay: HERE, qualityCheckRefusal: 'service_order_check_not_needed' }),
      { ...BILLING, stops: [{ reason: 'service_order_billing_time_not_chosen', message: 'x', jobIds: [], positionIds: [] }] },
      [
        {
          method: 'POST',
          match: /\/ready-for-billing$/,
          handler: () => status(409, { error: { code: 'conflict', message: 'x', details: { reason: 'service_order_not_ready_for_billing', stops: [] } } }),
        },
      ],
    )
    renderPage(true)

    await press(t('serviceOrderBilling.confirm.button'))
    expect(await screen.findByText(t('apiRefusal.reasons.service_order_not_ready_for_billing'))).toBeInTheDocument()
    expect(backend.callsTo(/\/ready-for-billing$/, 'POST')).toHaveLength(1)
    expect(screen.queryByText(t('serviceOrderBilling.confirm.title'))).not.toBeInTheDocument()
  })
})

// KAN-1277: a step the header leads with keeps its section's own button of the same name, so a drive
// cannot find either by the name alone; the section's carries a test id the drives press it by.
describe('KAN-1277: the section keeps its own button beside the header\'s, with a test id', () => {
  it('a new order: «Gruppe hinzufügen» is the header\'s filled button and «Positionen»\'s `jobs-add`, which opens the group dialog', async () => {
    const user = userEvent.setup()
    install(order({ jobs: [] }))
    renderPage()

    await loaded()
    const buttons = screen.getAllByRole('button', { name: t('serviceOrder.actions.addJob') })
    expect(buttons).toHaveLength(2)
    const own = screen.getByTestId('jobs-add')
    expect(own).toHaveTextContent(t('serviceOrder.actions.addJob'))
    expect(isPrimary(own)).toBe(false)
    expect(buttons.filter(isPrimary)).toHaveLength(1)
    await user.click(own)
    expect(await screen.findByRole('textbox', { name: (n) => n.startsWith(t('serviceOrder.jobs.dialog.name')) })).toBeInTheDocument()
  })
})
