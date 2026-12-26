// @vitest-environment jsdom
import { afterAll, beforeAll, describe, expect, it } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../../i18n'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { ALL_ENTITLEMENTS, ALL_GATED_CAPABILITIES, installFakeBackend, status, type FakeRoute } from '../../../../test/fakeBackend'
import type { BillingRead } from '../../../../api/types'
import { ServiceOrderDetailPage } from '../../pages/ServiceOrderDetailPage'
import { HISTORY, ORDER_ID, order } from '../../test/serviceOrderFixtures'
import { formatBillMinutes } from './billingTime'
import { BillingTab } from './BillingTab'

// KAN-816 (AS1-13): D11 «Rechnungsbereit» on the tab «Verrechnung» — the server's one review (red
// stops, yellow warnings), the time to bill per position by time, the customer's total, the cost
// ceiling and the terms; «Rechnungsbereit» is offered only without a stop, asks once naming the
// warnings, and is sent under If-Match; afterwards the package is shown as it was made.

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

function renderTab(current: BillingRead, extra: FakeRoute[] = []) {
  const backend = installFakeBackend([
    ...extra,
    me,
    { method: 'GET', match: BILLING_PATH, handler: () => current },
    { method: 'GET', match: ORDER_PATH, handler: () => order({ version: 7 }) },
    { method: 'GET', match: /\/history$/, handler: () => HISTORY },
  ])
  renderWithProviders(
    <Routes>
      <Route path="/aftersales/orders/:id" element={<ServiceOrderDetailPage />} />
    </Routes>,
    { route: `/aftersales/orders/${ORDER_ID}?tab=billing` },
  )
  return backend
}

describe('D11 «Rechnungsbereit» (KAN-816)', () => {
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

  it('lists every stop in red and every warning in yellow; «Rechnungsbereit» with a stop open is sent and refused', async () => {
    const backend = renderTab(
      billing({
        stops: [{ reason: 'service_order_billing_time_not_chosen', message: 'x', jobIds: [], positionIds: ['pos-1'] }],
        warnings: [{ reason: 'service_order_billing_counted_above_offered', message: 'x', jobIds: [], positionIds: ['pos-1'] }],
      }),
      [
        {
          method: 'POST',
          match: /\/ready-for-billing$/,
          handler: () => status(409, { error: { code: 'conflict', message: 'x', details: { reason: 'service_order_not_ready_for_billing', stops: [] } } }),
        },
      ],
    )

    const stops = await screen.findByTestId('billing-stops')
    expect(within(stops).getByText(t('serviceOrderBilling.reasons.service_order_billing_time_not_chosen'))).toBeInTheDocument()
    const warnings = screen.getByTestId('billing-warnings')
    expect(within(warnings).getByText(t('serviceOrderBilling.reasons.service_order_billing_counted_above_offered'))).toBeInTheDocument()
    expect(screen.getByTestId('billing-total')).toHaveTextContent("243.25")
    expect(screen.getByTestId('billing-terms')).toHaveTextContent(t('serviceOrderBilling.terms.sources.dealership_default'))

    // Never held back (KAN-847): sent at once, no dialog. KAN-1333: the refusal names the stops the
    // red box already lists, so no second red box says so again; the box is brought to the user.
    await userEvent.setup().click(screen.getByTestId('billing-confirm'))
    await waitFor(() => expect(screen.getByTestId('billing-stops')).toHaveFocus())
    expect(screen.getAllByText(t('serviceOrderBilling.reasons.service_order_billing_time_not_chosen'))).toHaveLength(1)
    expect(screen.queryByText(t('apiRefusal.reasons.service_order_not_ready_for_billing'))).not.toBeInTheDocument()
    expect(backend.calls.filter((c) => c.method === 'POST')).toHaveLength(1)
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  const NOT_READY = {
    method: 'POST' as const,
    match: /\/ready-for-billing$/,
    handler: () => status(409, { error: { code: 'conflict', message: 'x', details: { reason: 'service_order_not_ready_for_billing', stops: [] } } }),
  }

  it('KAN-1333: a stop that came up since the tab loaded appears in the red box once the press is refused; typed terms stay', async () => {
    const user = userEvent.setup()
    let refused = false
    renderTab(billing(), [
      {
        ...NOT_READY,
        handler: () => {
          refused = true
          return NOT_READY.handler()
        },
      },
      {
        method: 'GET',
        match: BILLING_PATH,
        handler: () =>
          refused
            ? billing({ stops: [{ reason: 'service_order_billing_clock_running', message: 'x', jobIds: [], positionIds: [] }] })
            : billing(),
      },
    ])
    await user.type(await screen.findByTestId('billing-cost-ceiling'), '500')
    await user.click(screen.getByTestId('billing-confirm'))
    const dialog = await screen.findByRole('dialog')
    await user.click(within(dialog).getByRole('button', { name: t('serviceOrderBilling.confirm.submit') }))

    const stops = await screen.findByTestId('billing-stops')
    expect(within(stops).getByText(t('serviceOrderBilling.reasons.service_order_billing_clock_running'))).toBeInTheDocument()
    expect(screen.queryByText(t('apiRefusal.reasons.service_order_not_ready_for_billing'))).not.toBeInTheDocument()
    expect((screen.getByTestId('billing-cost-ceiling') as HTMLInputElement).value).toContain('500')
  })

  it('KAN-1333: refused, but the stops are gone on the fresh read: the refusal is said, never silence', async () => {
    const user = userEvent.setup()
    renderTab(billing(), [NOT_READY])
    await user.click(await screen.findByTestId('billing-confirm'))
    await user.click(within(await screen.findByRole('dialog')).getByRole('button', { name: t('serviceOrderBilling.confirm.submit') }))
    expect(await screen.findByText(t('apiRefusal.reasons.service_order_not_ready_for_billing'))).toBeInTheDocument()
  })

  // KAN-1300 (nightly staging run, 2026-12-22): the tab's «Rechnungsbereit» had no variant and so was
  // filled like the header's due step — two buttons claimed to be the next step. It is outlined, as
  // «Qualitätskontrolle» is on «Arbeit & Zeit»; it keeps its place and test id and stays pressable
  // (the test above presses it with a stop open).
  it('on «Verrechnung» the one filled step button is the header\'s; the tab\'s «Rechnungsbereit» is outlined', async () => {
    renderTab(billing({ stops: [{ reason: 'service_order_billing_time_not_chosen', message: 'x', jobIds: [], positionIds: ['pos-1'] }] }))

    const confirm = await screen.findByTestId('billing-confirm')
    expect(confirm).toHaveAttribute('data-variant', 'default')
    expect(confirm).toBeEnabled()
    // Still says what is missing, above it.
    expect(screen.getByTestId('billing-stops')).toBeInTheDocument()

    const filled = screen.getAllByRole('button').filter((b) => b.getAttribute('data-variant') === 'filled')
    expect(filled).toHaveLength(1)
    // The header's due step (this order's car is not here yet: «Fahrzeug ist da»), not a button of the tab.
    expect(filled[0]).toHaveAccessibleName(t('serviceOrder.arrival.title'))
    expect(screen.getByTestId('billing-tab')).not.toContainElement(filled[0])
  })

  it('a typed time without minutes says so beside the field and sends nothing', async () => {
    const backend = renderTab(billing())
    const user = userEvent.setup()

    await user.click(await screen.findByTestId('billing-time-choice-pos-1'))
    await user.click(await screen.findByRole('option', { name: t('serviceOrderBilling.time.choices.typed') }))
    await user.click(screen.getByTestId('billing-time-take-pos-1'))

    expect(await screen.findByText(t('serviceOrderBilling.time.typedMissing'))).toBeInTheDocument()
    expect(backend.calls.some((c) => c.method === 'PUT')).toBe(false)
  })

  it('KAN-1104: names an addition job «Ergänzung n: <name>» beside its time, the plain job by its name', async () => {
    const plain = billing().times[0]
    renderTab(billing({
      times: [plain, { ...plain, positionId: 'pos-2', jobId: 'job-2', text: 'Scheiben', jobName: 'Service', jobAdditionNumber: 1 }],
    }))

    expect(await screen.findByTestId('billing-time-pos-2')).toHaveTextContent(
      t('serviceOrder.addition.title', { number: 1, name: 'Service' }),
    )
    expect(screen.getByTestId('billing-time-pos-1')).toHaveTextContent('Service')
    expect(screen.getByTestId('billing-time-pos-1')).not.toHaveTextContent(t('serviceOrder.addition.title', { number: 1, name: 'Service' }))
  })

  it('takes the proposed counted time under If-Match', async () => {
    const chosen = billing({
      version: 8,
      times: [{ ...billing().times[0], chosen: { choice: 'counted', minutes: '45.00', chosenAt: '2026-12-01T10:00:00Z', chosenBy: 'user-1' } }],
    })
    const backend = renderTab(billing(), [
      { method: 'PUT', match: /\/positions\/pos-1\/time-to-bill$/, handler: () => chosen },
    ])
    const user = userEvent.setup()

    await user.click(await screen.findByTestId('billing-time-take-pos-1'))

    await waitFor(() => expect(backend.calls.some((c) => c.method === 'PUT')).toBe(true))
    const call = backend.calls.find((c) => c.method === 'PUT')!
    expect(call.body).toEqual({ choice: 'counted' })
    expect(call.headers.get('If-Match')).toBe('7')
    expect(await screen.findByTestId('billing-time-chosen-pos-1')).toHaveTextContent(formatBillMinutes(t, '45.00'))
  })

  it('confirms once, naming the warnings, and then shows the package as it was made', async () => {
    const ready = billing({
      version: 9,
      readyForBilling: true,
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
    const backend = renderTab(
      billing({ warnings: [{ reason: 'service_order_billing_above_cost_ceiling', message: 'x', jobIds: [], positionIds: [] }] }),
      [{ method: 'POST', match: /\/ready-for-billing$/, handler: () => ready }],
    )
    const user = userEvent.setup()

    await user.click(await screen.findByTestId('billing-confirm'))
    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByText(t('serviceOrderBilling.reasons.service_order_billing_above_cost_ceiling'))).toBeInTheDocument()
    await user.click(within(dialog).getByRole('button', { name: t('serviceOrderBilling.confirm.submit') }))

    await waitFor(() => expect(backend.calls.some((c) => c.method === 'POST')).toBe(true))
    expect(backend.calls.find((c) => c.method === 'POST')!.headers.get('If-Match')).toBe('7')
    expect(await screen.findByTestId('billing-ready')).toBeInTheDocument()
    // KAN-902: when it was made, on the Betrieb's clock (10:00Z is 11:00 in Zurich), whatever the browser's zone.
    expect(screen.getByTestId('billing-ready')).toHaveTextContent('01.12.2026 11:00')
    expect(screen.getByTestId('billing-total')).toHaveTextContent('121.60')
    expect(screen.getByTestId('billing-terms')).toHaveTextContent(t('serviceOrderBilling.terms.codes.on_delivery'))
    expect(screen.queryByTestId('billing-confirm')).not.toBeInTheDocument()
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
    renderTab(billing({ version: 9, readyForBilling: true, package: PACKAGE, packageVersions: VERSIONS }))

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
    renderTab(billing({ version: 9, readyForBilling: true, package: PACKAGE, packageVersions: [before] }))

    const kept = await screen.findByTestId('billing-version-contents')
    expect(kept).toHaveTextContent(t('serviceOrderBilling.versions.plateNotRecorded'))
    expect(kept).not.toHaveTextContent(t('serviceOrderBilling.versions.noPlate'))
  })

  it('KAN-964 criterion 7 (D2 = A): a version kept without an address says «keine Adresse»', async () => {
    const none = { ...VERSIONS[1], invoiceRecipientAddressKind: 'none' as const, invoiceRecipientAddress: null, vehiclePlate: null }
    renderTab(billing({ version: 9, readyForBilling: true, package: PACKAGE, packageVersions: [none] }))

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
    renderTab(billing({ version: 9, readyForBilling: true, package: { ...PACKAGE, lines }, packageVersions: VERSIONS }))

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
    renderTab(billing({ version: 9, readyForBilling: true, package: { ...PACKAGE, lines }, packageVersions: VERSIONS }))

    const [line] = await screen.findAllByTestId('billing-package-line')
    expect(line).toHaveTextContent(/^Öl/)
    expect(line).not.toHaveTextContent('·')
    expect(screen.queryByTestId('billing-package-line-job')).not.toBeInTheDocument()
  })

  it('KAN-964: lists every version, the one taken back with who, when and why', async () => {
    renderTab(billing({ version: 9, readyForBilling: true, package: PACKAGE, packageVersions: VERSIONS }))

    const versions = await screen.findAllByTestId('billing-version')
    expect(versions).toHaveLength(2)
    expect(versions[0]).toHaveTextContent(t('serviceOrderBilling.versions.version', { version: 1 }))
    expect(versions[0]).toHaveTextContent(t('serviceOrderBilling.versions.takenBackBadge'))
    expect(within(versions[0]).getByTestId('billing-version-taken-back')).toHaveTextContent('Wischerblätter dazu')
    expect(within(versions[0]).getByTestId('billing-version-taken-back')).toHaveTextContent('01.12.2026 16:00')
    expect(versions[1]).not.toHaveTextContent(t('serviceOrderBilling.versions.takenBackBadge'))
    expect(screen.getByTestId('billing-ready')).toHaveTextContent(t('serviceOrderBilling.versions.current', { version: 2 }))
  })

  it('KAN-964: «Rechnungsbereit zurücknehmen» asks for the reason beside its field, then sends it under If-Match', async () => {
    const backend = renderTab(
      billing({ version: 9, readyForBilling: true, package: PACKAGE, packageVersions: VERSIONS.slice(1) }),
      [{ method: 'POST', match: /\/ready-for-billing\/take-back$/, handler: () => billing({ version: 10, packageVersions: VERSIONS.slice(1) }) }],
    )
    const user = userEvent.setup()

    await user.click(await screen.findByTestId('billing-take-back'))
    const dialog = await screen.findByRole('dialog', { name: t('serviceOrderBilling.takeBack.title') })
    await user.click(within(dialog).getByRole('button', { name: t('serviceOrderBilling.takeBack.submit') }))
    expect(await within(dialog).findByText(t('serviceOrderBilling.takeBack.reasonMissing'))).toBeInTheDocument()
    expect(backend.callsTo(/\/take-back$/, 'POST')).toHaveLength(0)

    await user.type(within(dialog).getByRole('textbox', { name: (n) => n.startsWith(t('serviceOrderBilling.takeBack.reason')) }), 'Falscher Ansatz')
    await user.click(within(dialog).getByRole('button', { name: t('serviceOrderBilling.takeBack.submit') }))

    await waitFor(() => expect(backend.callsTo(/\/take-back$/, 'POST')).toHaveLength(1))
    const [call] = backend.callsTo(/\/take-back$/, 'POST')
    expect(call.body).toEqual({ reason: 'Falscher Ansatz' })
    expect(call.headers.get('If-Match')).toBe('9')
    expect(await screen.findByTestId('billing-confirm')).toBeInTheDocument() // open again: «Rechnungsbereit» is offered
  })

  it('KAN-964: a refusal once Finance invoiced the version names the credit note', async () => {
    renderTab(
      billing({ version: 9, readyForBilling: true, package: PACKAGE, packageVersions: VERSIONS.slice(1) }),
      [{
        method: 'POST', match: /\/ready-for-billing\/take-back$/,
        handler: () => status(409, { error: { code: 'conflict', message: 'x', details: { reason: 'service_order_billing_invoiced', version: 2 } } }),
      }],
    )
    const user = userEvent.setup()
    await user.click(await screen.findByTestId('billing-take-back'))
    const dialog = await screen.findByRole('dialog', { name: t('serviceOrderBilling.takeBack.title') })
    await user.type(within(dialog).getByRole('textbox', { name: (n) => n.startsWith(t('serviceOrderBilling.takeBack.reason')) }), 'Zu spät')
    await user.click(within(dialog).getByRole('button', { name: t('serviceOrderBilling.takeBack.submit') }))
    expect(await within(dialog).findByText(t('apiRefusal.reasons.service_order_billing_invoiced', { version: '2' }))).toBeInTheDocument()
  })

  it('shows the terms locked under a credit block', async () => {
    renderTab(billing({ paymentTerms: { code: 'on_delivery', days: null, source: 'credit_block', locked: true, contactCode: 'net_30', orderCode: null } }))

    expect(await screen.findByText(t('serviceOrderBilling.terms.locked'))).toBeInTheDocument()
    expect(screen.getByTestId('billing-payment-terms')).toBeDisabled()
  })
})

// KAN-1234: after a failed check the «Angerechnet» cell carries a note; it widened the column and
// the durations beside it broke into «1 h 30» / «min». A duration is one value: it never wraps; the
// note wraps between its words, in the body font, with its own duration kept whole.
describe('«Zeit zum Verrechnen» keeps every duration on one line (KAN-1234)', () => {
  it('renders the offered, counted, before-fail and chosen times as unbreakable durations, the note outside the mono font', async () => {
    renderTab(
      billing({
        times: [
          {
            positionId: 'pos-1', jobId: 'job-1', jobName: 'Service', jobAdditionNumber: null, text: 'Bremsen', done: true, timeUnit: 'hours',
            offeredMinutes: '90.00', countedMinutes: '37.00', countedBeforeFailMinutes: '0.00',
            proposalCountedMinutes: '45.00', proposalCountedBeforeFailMinutes: '0.00', chosen: null,
          },
          {
            positionId: 'pos-2', jobId: 'job-1', jobName: 'Service', jobAdditionNumber: null, text: 'Räder', done: true, timeUnit: 'hours',
            offeredMinutes: '60.00', countedMinutes: '65.00', countedBeforeFailMinutes: '5.00',
            proposalCountedMinutes: '75.00', proposalCountedBeforeFailMinutes: '15.00',
            chosen: { choice: 'offered', minutes: '60.00' },
          },
        ] as BillingRead['times'],
      }),
    )
    const row = await screen.findByTestId('billing-time-pos-1')
    const durationOf = (scope: HTMLElement, text: string) => {
      const el = within(scope).getByText(text, { selector: 'span' })
      expect(el).toHaveStyle({ whiteSpace: 'nowrap' })
      return el
    }
    durationOf(row, formatBillMinutes(t, '90.00'))
    durationOf(row, formatBillMinutes(t, '37.00'))

    const note = within(row).getByTestId('billing-time-before-fail-pos-1')
    expect(note).toHaveTextContent(t('serviceOrderBilling.time.beforeFail', { time: formatBillMinutes(t, '0.00') }).replace(/<\/?duration>/g, ''))
    expect(note.getAttribute('style') ?? '').not.toContain('white-space')
    durationOf(note, formatBillMinutes(t, '0.00'))
    // The cell itself no longer sets the mono font, so the note reads in the body font.
    expect(note.closest('td')?.getAttribute('style') ?? '').not.toContain('font-family')

    const chosen = screen.getByTestId('billing-time-chosen-pos-2')
    durationOf(chosen, formatBillMinutes(t, '60.00'))
  })

  // KAN-1365: «Verrechnung» drew nothing until its read had answered, so a slow line showed an empty
  // tab and the drives photographed it as settled. It shows the order's loader meanwhile.
  it('shows the loader while the billing loads, never an empty tab', async () => {
    let answer: (value: BillingRead) => void = () => {}
    const pending = new Promise<BillingRead>((resolve) => {
      answer = resolve
    })
    installFakeBackend([me, { method: 'GET', match: BILLING_PATH, handler: () => pending }])
    const { container } = renderWithProviders(
      <BillingTab order={order({ version: 7 })} canWrite onChanged={() => {}} onReload={() => {}} />,
    )

    await waitFor(() => expect(container.querySelector('.mantine-Loader-root')).not.toBeNull())
    expect(screen.queryByTestId('billing-tab')).toBeNull()

    answer(billing())
    expect(await screen.findByTestId('billing-tab')).toBeInTheDocument()
    expect(container.querySelector('.mantine-Loader-root')).toBeNull()
  })
})
