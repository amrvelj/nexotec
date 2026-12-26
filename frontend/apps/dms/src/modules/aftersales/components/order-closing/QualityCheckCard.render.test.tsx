// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../../i18n'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { ALL_ENTITLEMENTS, ALL_GATED_CAPABILITIES, installFakeBackend, status, type FakeRoute } from '../../../../test/fakeBackend'
import type { BillingRead, QualityCheckRead, ServiceOrderRead } from '../../../../api/types'
import { ServiceOrderClosingPage } from '../../pages/ServiceOrderClosingPage'
import { ServiceOrderDetailPage } from '../../pages/ServiceOrderDetailPage'
import { HISTORY, LABOUR_BY_TIME, ORDER_ID, order } from '../../test/serviceOrderFixtures'

// KAN-815 (AS1-12): D10 «Qualitätskontrolle» as a card of «Abschluss» (KAN-1266) — offered once the
// work is done and a position needs it, else why not; no result is picked for the user; passed, or not
// passed with a note required beside the field; sent under If-Match; every check listed newest first, a
// fail still listed after a later pass (check 34); a refusal (check 33) in the UI language.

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

const FAIL: QualityCheckRead = {
  id: 'check-1', passed: false, note: 'Bremsflüssigkeit nicht entlüftet', checkedBy: 'user-2', checkedByLabel: 'Pia Brunner',
  checkedAt: '2026-11-27T09:00:00Z',
}
const PASS: QualityCheckRead = {
  id: 'check-2', passed: true, note: null, checkedBy: 'user-2', checkedByLabel: 'Pia Brunner', checkedAt: '2026-11-27T11:00:00Z',
}

/** The billing's review of an order whose check is still open, or not. */
function billing(checkOpen: boolean): BillingRead {
  return {
    orderId: ORDER_ID, version: 3, readyForBilling: false, warnings: [], times: [], stepMinutes: 15, totals: null, costCeiling: null,
    stops: checkOpen ? [{ reason: 'service_order_billing_check_open', message: 'x', jobIds: [], positionIds: [] }] : [],
    paymentTerms: { code: null, days: 30, source: 'dealership_default', locked: false, contactCode: null, orderCode: null },
    package: null, packageVersions: [],
  }
}

function install(current: ServiceOrderRead, extra: FakeRoute[] = [], checkOpen = !['service_order_check_passed_holds', 'service_order_check_not_needed'].includes(current.qualityCheckRefusal ?? '')) {
  let shown = current
  return installFakeBackend([
    // The order as a saved check answers it is the order from then on.
    ...extra.map((route) =>
      route.method === 'POST'
        ? { ...route, handler: (...args: Parameters<FakeRoute['handler']>) => {
            const answer = route.handler(...args)
            if (answer && typeof answer === 'object' && 'orderNumber' in answer) shown = answer as ServiceOrderRead
            return answer
          } }
        : route,
    ),
    me,
    { method: 'GET', match: ORDER_PATH, handler: () => shown },
    { method: 'GET', match: /\/billing$/, handler: () => billing(shown === current ? checkOpen : shown.qualityCheckFailed === true) },
    { method: 'GET', match: /\/clocks$/, handler: () => [] },
    { method: 'GET', match: /\/history$/, handler: () => HISTORY },
  ])
}

function renderPage(path = `/aftersales/orders/${ORDER_ID}/closing`) {
  renderWithProviders(
    <Routes>
      <Route path="/aftersales/orders/:id" element={<ServiceOrderDetailPage />} />
      <Route path="/aftersales/orders/:id/closing" element={<ServiceOrderClosingPage />} />
    </Routes>,
    { route: path },
  )
}

/** The card «Qualitätskontrolle» once the page is there. */
const card = async () => {
  const region = await screen.findByRole('region', { name: t('serviceOrder.qualityCheck.title') })
  return { region, ...within(region) }
}
const pick = async (user: ReturnType<typeof userEvent.setup>, result: 'passed' | 'failed') =>
  user.click((await card()).getByRole('button', { name: t(`serviceOrder.qualityCheck.${result}`) }))
const save = async (user: ReturnType<typeof userEvent.setup>) => user.click((await card()).getByTestId('quality-check-save'))

describe('D10 the quality check (KAN-815)', () => {
  it('a fail needs its note beside the field; the check is sent under If-Match and the order answered', async () => {
    const backend = install(order({ workshopStatus: 'work_done', qualityCheckRefusal: null, qualityChecks: [] }), [
      {
        method: 'POST',
        match: /\/quality-checks$/,
        handler: () => order({ version: 4, workshopStatus: 'in_work', qualityCheckFailed: true, qualityChecks: [FAIL] }),
      },
    ])
    const user = userEvent.setup()
    renderPage()

    const { region, getByRole, queryByTestId } = await card()
    expect(region).toHaveAttribute('data-state', 'open')
    // Nothing is picked for the user: saving without a result says so and sends nothing.
    const results = within(getByRole('group', { name: t('serviceOrderClosing.check.resultGroup') }))
    for (const pill of results.getAllByRole('button')) expect(pill).toHaveAttribute('aria-pressed', 'false')
    expect(queryByTestId('quality-check-note')).not.toBeInTheDocument()
    await save(user)
    expect(await screen.findByText(t('serviceOrderClosing.check.resultMissing'))).toBeInTheDocument()
    await pick(user, 'failed')
    expect(screen.getByText('Noch offen: Kontrolle speichern.')).toBeInTheDocument()
    await save(user)
    expect(await screen.findByText(t('serviceOrder.qualityCheck.noteMissing'))).toBeInTheDocument()
    expect(backend.calls.some((c) => c.method === 'POST')).toBe(false)

    await user.type(screen.getByRole('textbox', { name: (n) => n.startsWith(t('serviceOrderClosing.check.failNote')) }), 'Bremsflüssigkeit nicht entlüftet')
    await save(user)
    await waitFor(() => expect(backend.calls.some((c) => c.method === 'POST')).toBe(true))
    const call = backend.calls.find((c) => c.method === 'POST')!
    expect(call.body).toEqual({ passed: false, note: 'Bremsflüssigkeit nicht entlüftet' })
    expect(call.headers.get('If-Match')).toBe('3')

    // The order as it is now: the check listed, the card red with the way back, the bar naming the rework.
    expect(await screen.findByText(t('serviceOrders.qualityCheck.failed'))).toBeInTheDocument()
    expect(screen.getAllByTestId('quality-check-entry')).toHaveLength(1)
    expect((await card()).region).toHaveAttribute('data-state', 'failed')
    expect(screen.queryByTestId('quality-check-save')).not.toBeInTheDocument()
    expect(await screen.findByText('Noch offen: Kontrolle nicht bestanden (Nacharbeit).')).toBeInTheDocument()
    await user.click((await card()).getByRole('button', { name: t('serviceOrderClosing.toOrder') }))
    expect(await screen.findByRole('region', { name: t('serviceOrder.tabs.work') })).toBeInTheDocument()
  })

  it('names the positions that need the check, and who did them', async () => {
    const [job] = order().jobs
    const positions = [
      { ...LABOUR_BY_TIME, checkNeeded: true, state: 'done' as const, doneByLabel: 'Ivan Petrović' },
      { ...LABOUR_BY_TIME, id: 'pos-3', text: 'Reifen', checkNeeded: false },
    ]
    install(order({ workshopStatus: 'work_done', qualityCheckRefusal: null, jobs: [{ ...job, positions }] }))
    renderPage()
    expect((await card()).getByTestId('quality-check-needed')).toHaveTextContent(
      'Prüfung nötig: Jahresservice nach Herstellervorgabe (Ivan Petrović).',
    )
    expect(screen.getByText('Sie kontrollieren als Sandra Keller.')).toBeInTheDocument()
  })

  it('a fail is still listed after a later pass, newest first, with who and the note (check 34)', async () => {
    install(order({ workshopStatus: 'checked', qualityChecks: [PASS, FAIL], qualityCheckRefusal: 'service_order_check_passed_holds' }))
    renderPage()
    const entries = await screen.findAllByTestId('quality-check-entry')
    expect(entries).toHaveLength(2)
    expect(entries[0]).toHaveTextContent(t('serviceOrder.qualityCheck.passed'))
    expect(entries[1]).toHaveTextContent(t('serviceOrder.qualityCheck.failed'))
    expect(entries[1]).toHaveTextContent('Bremsflüssigkeit nicht entlüftet')
    expect(entries[1]).toHaveTextContent('Pia Brunner')
    expect(screen.queryByText(t('serviceOrders.qualityCheck.failed'))).not.toBeInTheDocument()
    expect((await card()).region).toHaveAttribute('data-state', 'done')
  })

  it('KAN-898: a check reads its time in the Betrieb\'s zone (Europe/Zurich), whatever the browser\'s', async () => {
    // A browser off Swiss time, whatever the machine's own zone (ui-formats.md's pattern).
    const tz = process.env.TZ
    process.env.TZ = 'America/New_York'
    try {
      install(order({ workshopStatus: 'checked', qualityChecks: [PASS, FAIL], qualityCheckRefusal: 'service_order_check_passed_holds' }))
      renderPage()
      const entries = await screen.findAllByTestId('quality-check-entry')
      // 11:00Z and 09:00Z on 27 November (CET, UTC+1) are 12:00 and 10:00 in Zurich (06:00 and 04:00 in New York).
      expect(entries[0]).toHaveTextContent('27.11.2026 12:00')
      expect(entries[1]).toHaveTextContent('27.11.2026 10:00')
      expect(entries[1]).not.toHaveTextContent('04:00')
    } finally {
      if (tz === undefined) delete process.env.TZ
      else process.env.TZ = tz
    }
  })

  it('while the work is not done, no check is offered and the card says why', async () => {
    install(order({ qualityCheckRefusal: 'service_order_check_work_not_done' }))
    renderPage()
    expect(await screen.findByTestId('quality-check-refusal')).toHaveTextContent(
      t('serviceOrder.qualityCheck.refusal.service_order_check_work_not_done'),
    )
    expect(screen.queryByTestId('quality-check-save')).not.toBeInTheDocument()
  })

  // A position opened again after a passed check: the pass still counts for the billing's review (no
  // stop for the check) while the work is open, and once it is done a new check is asked.
  it('a check that must be repeated is open and says the work is not done, never «Keine Position verlangt eine Prüfung»', async () => {
    const [job] = order().jobs
    const jobs = [{ ...job, positions: [{ ...LABOUR_BY_TIME, checkNeeded: true, state: 'open' as const }] }]
    install(order({ workshopStatus: 'car_here', qualityChecks: [PASS], qualityCheckRefusal: 'service_order_check_work_not_done', jobs }), [], false)
    renderPage()
    const { region, getByTestId } = await card()
    expect(getByTestId('quality-check-needed')).toHaveTextContent('Prüfung nötig: Jahresservice nach Herstellervorgabe.')
    expect(getByTestId('quality-check-refusal')).toHaveTextContent(t('serviceOrder.qualityCheck.refusal.service_order_check_work_not_done'))
    expect(region).toHaveAttribute('data-state', 'open')
  })

  it('no position needs a check: the card says so and is done, also while the work is open', async () => {
    install(order({ qualityCheckRefusal: 'service_order_check_work_not_done' }), [], false)
    renderPage()
    const { region, getByTestId } = await card()
    expect(getByTestId('quality-check-refusal')).toHaveTextContent(t('serviceOrder.qualityCheck.refusal.service_order_check_not_needed'))
    expect(region).toHaveAttribute('data-state', 'done')
  })

  it('KAN-880: while a pass holds, no further check is offered and the card says why', async () => {
    install(order({ workshopStatus: 'checked', qualityChecks: [PASS], qualityCheckRefusal: 'service_order_check_passed_holds' }))
    renderPage()
    expect(await screen.findByTestId('quality-check-refusal')).toHaveTextContent(
      t('serviceOrder.qualityCheck.refusal.service_order_check_passed_holds'),
    )
    expect(screen.queryByTestId('quality-check-save')).not.toBeInTheDocument()
  })

  it('somebody who clocked on the order is refused in one sentence in the UI language (check 33)', async () => {
    install(order({ workshopStatus: 'work_done', qualityCheckRefusal: null }), [
      {
        method: 'POST',
        match: /\/quality-checks$/,
        handler: () => status(409, { error: { code: 'conflict', message: 'x', details: { reason: 'service_order_checker_clocked' } } }),
      },
    ])
    const user = userEvent.setup()
    renderPage()
    await pick(user, 'passed')
    await save(user)
    expect(await (await card()).findByText(t('apiRefusal.reasons.service_order_checker_clocked'))).toBeInTheDocument()
  })

  it('the card asks the person who clocked for the reason and says it is shown as «Selbstkontrolle» (KAN-1103, check 33)', async () => {
    const SELF: QualityCheckRead = {
      id: 'check-3', passed: true, note: null, checkedBy: 'user-1', checkedByLabel: 'Sandra Keller',
      checkedAt: '2026-11-27T12:00:00Z', selfCheck: true, selfCheckReason: 'Samstag allein in der Werkstatt',
    }
    const backend = install(order({ workshopStatus: 'work_done', qualityCheckRefusal: null, qualityCheckSelf: true, qualityChecks: [] }), [
      { method: 'POST', match: /\/quality-checks$/, handler: () => order({ version: 4, workshopStatus: 'checked', qualityChecks: [SELF] }) },
    ])
    const user = userEvent.setup()
    renderPage()
    await pick(user, 'passed')
    expect((await card()).getByTestId('quality-check-self-notice')).toHaveTextContent(t('serviceOrder.qualityCheck.selfCheckNotice'))

    // The reason is required beside its field: nothing is sent without it.
    await save(user)
    expect(await screen.findByText(t('serviceOrder.qualityCheck.selfCheckReasonMissing'))).toBeInTheDocument()
    expect(backend.calls.some((c) => c.method === 'POST')).toBe(false)

    await user.type(screen.getByTestId('quality-check-self-reason'), 'Samstag allein in der Werkstatt')
    await save(user)
    await waitFor(() => expect(backend.calls.some((c) => c.method === 'POST')).toBe(true))
    expect(backend.calls.find((c) => c.method === 'POST')!.body).toEqual({
      passed: true, selfCheckReason: 'Samstag allein in der Werkstatt',
    })

    // The card shows «Selbstkontrolle» with the reason, the name and the time.
    const entry = await screen.findByTestId('quality-check-entry')
    expect(within(entry).getByTestId('quality-check-self')).toHaveTextContent(t('serviceOrder.qualityCheck.selfCheck'))
    expect(entry).toHaveTextContent('Samstag allein in der Werkstatt')
    expect(entry).toHaveTextContent('Sandra Keller')
    expect(entry).toHaveTextContent('27.11.2026 13:00')
  })

  it('somebody who did not clock is never asked for a reason (KAN-1103)', async () => {
    const backend = install(order({ workshopStatus: 'work_done', qualityCheckRefusal: null, qualityCheckSelf: false }), [
      { method: 'POST', match: /\/quality-checks$/, handler: () => order({ version: 4, workshopStatus: 'checked', qualityChecks: [PASS] }) },
    ])
    const user = userEvent.setup()
    renderPage()
    await pick(user, 'passed')
    expect(screen.queryByTestId('quality-check-self-notice')).not.toBeInTheDocument()
    expect(screen.queryByTestId('quality-check-self-reason')).not.toBeInTheDocument()
    await save(user)
    await waitFor(() => expect(backend.calls.some((c) => c.method === 'POST')).toBe(true))
    expect(backend.calls.find((c) => c.method === 'POST')!.body).toEqual({ passed: true })
  })

  // Check 34 holds once the order is ready for billing too, where the cards are gone.
  it('the checks stay readable once the order is ready for billing', async () => {
    install(order({ state: 'ready_for_billing', workshopStatus: 'ready_for_pickup', qualityChecks: [PASS, FAIL] }), [], false)
    renderPage()
    expect(await screen.findAllByTestId('quality-check-entry')).toHaveLength(2)
    expect(screen.queryByRole('region', { name: t('serviceOrder.qualityCheck.title') })).not.toBeInTheDocument()
  })

  it('«Verlauf» names a self-check with its reason (KAN-1103)', async () => {
    install(order({ workshopStatus: 'checked', qualityCheckRefusal: 'service_order_check_passed_holds' }), [
      {
        method: 'GET',
        match: /\/history$/,
        handler: () => ({
          ...HISTORY,
          items: [{
            ...HISTORY.items[0], id: 'h-self', action: 'service_order_quality_checked', before: null,
            after: { passed: true, note: null, selfCheck: true, selfCheckReason: 'Samstag allein in der Werkstatt' },
          }],
        }),
      },
    ])
    renderPage(`/aftersales/orders/${ORDER_ID}?tab=history`)
    expect(await screen.findByText(t('serviceOrder.qualityCheck.selfCheckLine', { reason: 'Samstag allein in der Werkstatt' }))).toBeInTheDocument()
  })
})
