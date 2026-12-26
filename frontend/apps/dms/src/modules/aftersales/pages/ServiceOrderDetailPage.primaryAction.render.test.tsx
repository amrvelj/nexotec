// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { screen, waitFor } from '@testing-library/react'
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

// The header's primary is the one filled button (DetailHeader: primary «filled», alternative «default»).
const isPrimary = (b: HTMLElement) => b.getAttribute('data-variant') === 'filled'

describe('KAN-950: the order page leads with the step the order is at', () => {
  it('an order without a group leads with «Gruppe hinzufügen», which opens the group dialog', async () => {
    const user = userEvent.setup()
    install(order({ jobs: [] }))
    renderPage()

    await screen.findByText('WA-2026-0406')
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

    await screen.findByText('WA-2026-0406')
    expect(screen.queryAllByRole('button', { name: t('serviceOrder.actions.recordAnswer') }).filter(isPrimary)).toHaveLength(0)
    expect(screen.getAllByRole('button', { name: t('serviceOrder.actions.addJob') }).filter(isPrimary)).toHaveLength(1)
  })

  it('a group without a position can take an answer (check 150): «Antwort erfassen» leads, enabled', async () => {
    // KAN-1173: «Antwort erfassen» leads while a group waits for the answer.
    install(order({ waitingForAnswer: true, jobs: order().jobs.map((job) => ({ ...job, positions: [] })) }))
    renderPage()

    await screen.findByText('WA-2026-0406')
    const answer = screen.getAllByRole('button', { name: t('serviceOrder.actions.recordAnswer') }).find(isPrimary)
    expect(answer).toBeEnabled()
  })

  it('an order with a position waiting for the answer leads with «Antwort erfassen», enabled', async () => {
    install(order({ waitingForAnswer: true }))
    renderPage()

    await screen.findByText('WA-2026-0406')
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

    await screen.findByText('WA-2026-0406')
    await user.click(screen.getByRole('button', { name: t('common.moreActions') }))
    expect(await screen.findByRole('menuitem', { name: recordAnswer })).toBeDisabled()
    expect(screen.getByText(t('serviceOrder.answer.noJobs'))).toBeInTheDocument()
  })

  it('a group that can take an answer: the overflow entry is enabled', async () => {
    const user = userEvent.setup()
    install(order())
    renderPage()

    await screen.findByText('WA-2026-0406')
    await user.click(screen.getByRole('button', { name: t('common.moreActions') }))
    expect(await screen.findByRole('menuitem', { name: recordAnswer })).toBeEnabled()
    expect(screen.queryByText(t('serviceOrder.answer.noJobs'))).not.toBeInTheDocument()
  })
})

// KAN-1173 (Anto, 2026-12-19, option A): the filled button is the step that is due — the earliest
// open step of the road; the step that loses stays where it is.
describe('KAN-1173: the filled button is the step that is due', () => {
  const HERE: StayRead = {
    id: 'stay-1', arrivedAt: '2026-11-27T07:30:00Z', arrivedBy: 'user-1', arrivedByLabel: 'Sandra Keller', arrivalChannel: 'desk',
    arrivalMileage: 63100, previousMileage: 63000, mileageBelowPrevious: false, keyTag: null, parkingPlace: null, remark: null,
    departedAt: null, orders: [{ id: ORDER_ID, orderNumber: 'WA-2026-0406', state: 'accepted' }],
  }
  const BILLING: BillingRead = {
    orderId: ORDER_ID, version: 1, readyForBilling: false, stops: [], warnings: [], times: [], stepMinutes: 15,
    totals: { net: '434.85', vatLines: [{ rate: '8.10', net: '434.85', vat: '35.22' }], vat: '35.22', total: '470.07', rounding: '-0.02', roundedTotal: '470.05' },
    costCeiling: null,
    paymentTerms: { code: null, days: 30, source: 'dealership_default', locked: false, contactCode: null, orderCode: null },
    package: null,
    packageVersions: [],
  }
  const primaryNamed = async (name: string) => {
    await screen.findByText('WA-2026-0406')
    return screen.getAllByRole('button', { name }).find(isPrimary)
  }
  const filled = () => screen.getAllByRole('button').filter(isPrimary)

  it('every answer in, the car not here: «Fahrzeug ist da» leads, «Antwort erfassen» is the alternative', async () => {
    install(order({ waitingForAnswer: false, stay: null }))
    renderPage()

    expect(await primaryNamed(t('serviceOrder.arrival.title'))).toBeEnabled()
    expect(filled()).toHaveLength(1)
    const answer = screen.getAllByRole('button', { name: t('serviceOrder.actions.recordAnswer') })
    expect(answer.some((b) => b.getAttribute('data-variant') === 'default')).toBe(true)
  })

  // KAN-1273 (drive «Ein Werkstatttag» step 05): a new order's group from the catalogue is a draft,
  // which the server's waitingForAnswer does not count; its answer is still the step that is due.
  it('a new order whose group is a draft: «Antwort erfassen» leads, «Fahrzeug ist da» is the alternative', async () => {
    const fresh = order({ waitingForAnswer: false, stay: null })
    install({ ...fresh, jobs: fresh.jobs.map((job) => ({ ...job, answerState: 'draft' as const })) })
    renderPage()

    expect(await primaryNamed(t('serviceOrder.actions.recordAnswer'))).toBeEnabled()
    expect(filled()).toHaveLength(1)
    const arrival = screen.getAllByRole('button', { name: t('serviceOrder.arrival.title') })
    expect(arrival.some((b) => b.getAttribute('data-variant') === 'default')).toBe(true)
  })

  it('an answer still open wins over a due check: «Antwort erfassen» leads (step 11)', async () => {
    install(order({ waitingForAnswer: true, stay: HERE, qualityCheckRefusal: null }))
    renderPage()

    expect(await primaryNamed(t('serviceOrder.actions.recordAnswer'))).toBeEnabled()
    expect(filled()).toHaveLength(1)
  })

  it('the car is here and a check is due: «Qualitätskontrolle» leads and opens D10', async () => {
    const user = userEvent.setup()
    install(order({ stay: HERE, qualityCheckRefusal: null }))
    renderPage()

    const check = await primaryNamed(t('serviceOrder.qualityCheck.title'))
    expect(check).toBeEnabled()
    await user.click(check as HTMLElement)
    expect(await screen.findByRole('dialog')).toBeInTheDocument()
  })

  it('the check passed: «Rechnungsbereit» leads, opens «Verrechnung» and asks to confirm (step 13)', async () => {
    const user = userEvent.setup()
    install(order({ stay: HERE, qualityCheckRefusal: 'service_order_check_passed_holds' }), BILLING)
    renderPage(true)

    const ready = await primaryNamed(t('serviceOrderBilling.confirm.button'))
    expect(ready).toBeEnabled()
    await user.click(ready as HTMLElement)
    expect(await screen.findByTestId('billing-tab')).toBeInTheDocument()
    expect(await screen.findByText(t('serviceOrderBilling.confirm.title'))).toBeInTheDocument()
  })

  it('the ask runs once: back on «Verrechnung» later, no dialog opens by itself', async () => {
    const user = userEvent.setup()
    install(order({ stay: HERE, qualityCheckRefusal: 'service_order_check_passed_holds' }), BILLING)
    renderPage(true)

    await user.click((await primaryNamed(t('serviceOrderBilling.confirm.button'))) as HTMLElement)
    await user.click(await screen.findByRole('button', { name: t('common.cancel') }))
    await user.click(screen.getByRole('tab', { name: new RegExp(t('serviceOrder.tabs.positions')) }))
    await user.click(screen.getByRole('tab', { name: new RegExp(t('serviceOrder.tabs.billing')) }))
    expect(await screen.findByTestId('billing-tab')).toBeInTheDocument()
    expect(screen.queryByText(t('serviceOrderBilling.confirm.title'))).not.toBeInTheDocument()
  })

  it('with a stop open the header\'s «Rechnungsbereit» is sent at once, as the tab\'s button is (KAN-847)', async () => {
    const user = userEvent.setup()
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

    await user.click((await primaryNamed(t('serviceOrderBilling.confirm.button'))) as HTMLElement)
    // KAN-1333: the red box on «Verrechnung» lists the stops and takes the focus; no second one.
    await waitFor(() => expect(screen.getByTestId('billing-stops')).toHaveFocus())
    expect(screen.queryByText(t('apiRefusal.reasons.service_order_not_ready_for_billing'))).not.toBeInTheDocument()
    expect(backend.callsTo(/\/ready-for-billing$/, 'POST')).toHaveLength(1)
    expect(screen.queryByText(t('serviceOrderBilling.confirm.title'))).not.toBeInTheDocument()
  })

  it('leaving «Verrechnung» before it has loaded ends the ask: the next visit presses nothing', async () => {
    const user = userEvent.setup()
    let answer: (value: BillingRead) => void = () => {}
    const first = new Promise<BillingRead>((resolve) => {
      answer = resolve
    })
    // Every billing read waits for `answer` — StrictMode reads it twice — so the user leaves first.
    install(order({ stay: HERE, qualityCheckRefusal: 'service_order_check_passed_holds' }), () => first)
    renderPage(true)

    await user.click((await primaryNamed(t('serviceOrderBilling.confirm.button'))) as HTMLElement)
    await user.click(screen.getByRole('tab', { name: new RegExp(t('serviceOrder.tabs.positions')) }))
    answer(BILLING)
    await user.click(screen.getByRole('tab', { name: new RegExp(t('serviceOrder.tabs.billing')) }))
    expect(await screen.findByTestId('billing-tab')).toBeInTheDocument()
    expect(screen.queryByText(t('serviceOrderBilling.confirm.title'))).not.toBeInTheDocument()
  })

  // KAN-1258 (Anto, option A): while the work runs, a position needing the check puts
  // «Qualitätskontrolle» in front, disabled with the reason; with none, «Rechnungsbereit» leads.
  const withCheck = (checkNeeded: boolean) =>
    order().jobs.map((job) => ({ ...job, positions: job.positions.map((p) => (p.id === LABOUR_BY_TIME.id ? { ...p, checkNeeded } : p)) }))

  it('the work still runs and a position needs the check: «Qualitätskontrolle» leads, disabled with the reason', async () => {
    const user = userEvent.setup()
    install(order({ stay: HERE, qualityCheckRefusal: 'service_order_check_work_not_done', jobs: withCheck(true) }))
    renderPage()

    const check = await primaryNamed(t('serviceOrder.qualityCheck.title'))
    expect(check).toBeDisabled()
    expect(filled()).toHaveLength(1)
    await user.hover((check as HTMLElement).parentElement as HTMLElement)
    expect(await screen.findByText(t('serviceOrder.qualityCheck.refusal.service_order_check_work_not_done'))).toBeInTheDocument()
  })

  it('the work still runs and no position needs the check: «Rechnungsbereit» leads, enabled', async () => {
    install(order({ stay: HERE, qualityCheckRefusal: 'service_order_check_work_not_done', jobs: withCheck(false) }), BILLING)
    renderPage()

    expect(await primaryNamed(t('serviceOrderBilling.confirm.button'))).toBeEnabled()
    expect(filled()).toHaveLength(1)
  })

  it('ready for billing: «Fahrzeug übergeben» leads, with no alternative beside it', async () => {
    install(order({ state: 'ready_for_billing', stay: HERE, workshopStatus: 'ready_for_pickup' }))
    renderPage()

    expect(await primaryNamed(t('serviceOrder.handover.title'))).toBeEnabled()
    expect(screen.queryAllByRole('button', { name: t('serviceOrder.arrival.title') })).toHaveLength(0)
  })

  it('KAN-1333: the car handed over: no step is left, so no filled or greyed «Fahrzeug übergeben»; the menu says why', async () => {
    const user = userEvent.setup()
    install(order({ state: 'ready_for_billing', stay: { ...HERE, departedAt: '2026-11-27T17:00:00Z' }, workshopStatus: 'handed_over' }))
    renderPage()

    await screen.findByText('WA-2026-0406')
    expect(filled()).toHaveLength(0)
    expect(screen.queryAllByRole('button', { name: t('serviceOrder.handover.title') })).toHaveLength(0)
    await user.click(screen.getByRole('button', { name: t('common.moreActions') }))
    expect(await screen.findByRole('menuitem', { name: (n) => n.startsWith(t('serviceOrder.handover.title')) })).toBeDisabled()
    expect(screen.getByText(t('serviceOrder.handover.alreadyLeft'))).toBeInTheDocument()
  })
})

// KAN-1277: a step the header leads with keeps its tab's own button of the same name, so a drive
// cannot find either by the name alone; the tab's carries a test id the drives press it by.
describe('KAN-1277: the tab keeps its own button beside the header\'s, with a test id', () => {
  it('a new order: «Gruppe hinzufügen» is the header\'s filled button and «Positionen»\'s `jobs-add`, which opens the group dialog', async () => {
    const user = userEvent.setup()
    install(order({ jobs: [] }))
    renderPage()

    await screen.findByText('WA-2026-0406')
    const buttons = screen.getAllByRole('button', { name: t('serviceOrder.actions.addJob') })
    expect(buttons).toHaveLength(2)
    const tabs = screen.getByTestId('jobs-add')
    expect(tabs).toHaveTextContent(t('serviceOrder.actions.addJob'))
    expect(isPrimary(tabs)).toBe(false)
    expect(buttons.filter(isPrimary)).toHaveLength(1)
    await user.click(tabs)
    expect(await screen.findByRole('textbox', { name: (n) => n.startsWith(t('serviceOrder.jobs.dialog.name')) })).toBeInTheDocument()
  })
})
