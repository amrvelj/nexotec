// @vitest-environment jsdom
import { afterAll, afterEach, beforeAll, describe, expect, it } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { cleanup, fireEvent, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend, readerSession, status, type FakeRequest, type FakeRoute } from '../../../test/fakeBackend'
import { contact } from '../../../test/fixtures'
import { enterDate } from '../../../test/enterDate'
import type { ContactRead, SalesContractHandoverRead, SalesContractRead } from '../../../api/types'
import { ContractDetailPage } from './ContractDetailPage'

// KAN-1376 (HO-02; H-1, H-1a, H-1b, H-4): a pending contract takes «Anzahlung» and «zahlbar bis»
// in its Preisaufbau, where something is left to pay; the region «Übergabe» of a signed one shows
// what is asked for and until when, marks a passed due day, and takes a new amount agreed after
// signing through the handover's own version.

const PENDING = {
  id: 'k1',
  contractNumber: 'C-000043',
  offerNumber: 'O-000043',
  status: 'pending',
  contactId: 'cust-1',
  contactLabel: 'Ursula Vogt',
  vehicleSource: 'manual',
  vehicleLabel: 'Volkswagen ID.4 Pro',
  manualVehicleCondition: 'new',
  manualBasePrice: '52000.00',
  vehicleSnapshotFrozenAt: '2026-12-09T08:05:00Z',
  basePrice: '52000.00',
  optionsTotal: '0.00',
  listPrice: '52000.00',
  accessoriesTotal: '0.00',
  totalBeforeDiscount: '52000.00',
  discountType: null,
  discountValue: null,
  discountAmount: '0.00',
  grossPrice: '52000.00',
  margin: null,
  tradeInValue: null,
  payable: '52000.00',
  financing: 'leasing',
  leasingDownPayment: '5000.00',
  leasingTermMonths: 48,
  leasingKmPerYear: 15000,
  depositAmount: null,
  depositDueDate: null,
  isInvoiceable: true,
  isLegacy: false,
  containers: [
    { id: 'contact', requirement: 'required', status: 'complete' },
    { id: 'vehicle', requirement: 'required', status: 'complete' },
    { id: 'pricing', requirement: 'required', status: 'complete' },
    { id: 'trade_in', requirement: 'optional', status: 'not_started' },
  ],
  vehicleCondition: 'new',
  version: 3,
} as unknown as SalesContractRead

const SIGNED = { ...PENDING, status: 'confirmed', signedAt: '2026-12-09T09:00:00Z', version: 4 } as SalesContractRead

const HANDOVER: SalesContractHandoverRead = {
  contractId: 'k1', deliveryDate: null, deliveryTime: null, deliveryTentative: false, version: 2, updatedAt: null,
  depositAmount: null, depositDueDate: null, depositAgreed: false, depositOverdue: false, depositAgreedAt: null, depositAgreedByLabel: null,
}

// A buyer with a domicile address: «Vertrag bestätigen» is enabled for it (D-20).
const ADDRESS = {
  id: 'a1', addressType: 'domicile', addressStreet: 'Bahnhofstrasse', addressLine2: null, addressHouseNumber: '1',
  addressPostalCode: '8001', addressLocality: 'Zürich', addressCountry: 'CH', isPrimary: true,
} as unknown as NonNullable<ContactRead['address']>

// A reader «ohne Preise» in Verkauf, who may write nothing.
const READER = readerSession({ sales: false }, { writableCapabilities: [] })

const tr = (key: string, params?: Record<string, unknown>) => i18n.t(key, params ?? {})
const CONTRACT = /^\/sales\/contracts\/k1$/
const DEPOSIT = /^\/sales\/contracts\/k1\/handover\/deposit$/

const routes = (contract: () => SalesContractRead, handover: () => SalesContractHandoverRead = () => HANDOVER): FakeRoute[] => [
  { method: 'GET', match: CONTRACT, handler: () => contract() },
  { match: /^\/sales\/contracts\/k1\/documents$/, handler: () => ({ items: [], nextCursor: null }) },
  { match: /^\/sales\/contracts\/k1\/versions$/, handler: () => ({ items: [] }) },
  { match: /^\/sales\/contracts\/k1\/line-items$/, handler: () => ({ items: [] }) },
  { method: 'GET', match: /^\/sales\/contracts\/k1\/handover$/, handler: () => handover() },
  { match: /^\/integrations\/capabilities\/packages$/, handler: () => ({ capabilityCode: 'packages', granted: true }) },
  { match: /^\/contacts\/cust-1$/, handler: () => contact({ id: 'cust-1', firstName: 'Ursula', lastName: 'Vogt', address: ADDRESS }) },
]

function renderPage() {
  renderWithProviders(
    <Routes>
      <Route path="/sales/contracts/:id" element={<ContractDetailPage />} />
    </Routes>,
    { route: '/sales/contracts/k1' },
  )
}

const refusal = (details: Record<string, unknown>) =>
  status(422, { error: { code: 'unprocessable_entity', message: 'english, never shown', details } })

const fields = async () => within(await screen.findByTestId('deal-deposit'))
const amountIn = (scope: ReturnType<typeof within>) => scope.getByLabelText(tr('contractDetail.deposit.amount')) as HTMLInputElement
const dueDayIn = (scope: ReturnType<typeof within>) => scope.getByLabelText(tr('contractDetail.deposit.dueDate')) as HTMLInputElement
const confirmButton = () => screen.getByRole('button', { name: tr('contractDetail.actions.confirm') })
/** Why «Vertrag bestätigen» cannot be pressed: its tooltip. */
const confirmReason = async () => {
  expect(confirmButton()).toBeDisabled()
  fireEvent.mouseEnter(confirmButton().parentElement!)
  return (await screen.findByRole('tooltip')).textContent
}
const region = async () => within(await screen.findByRole('region', { name: tr('contractDetail.handover.title') }))

// Date-only values read the same in a browser west of UTC.
let tz: string | undefined
beforeAll(() => {
  tz = process.env.TZ
  process.env.TZ = 'Pacific/Honolulu'
})
afterAll(() => {
  if (tz === undefined) delete process.env.TZ
  else process.env.TZ = tz
})
afterEach(() => cleanup())

describe('ContractDetailPage — the deposit of a pending contract (KAN-1376, H-1)', () => {
  function backendThatSaves() {
    let current = PENDING
    return installFakeBackend([
      {
        method: 'PATCH',
        match: CONTRACT,
        handler: (req) => {
          current = { ...current, ...(req.body as object), version: current.version + 1 }
          return current
        },
      },
      ...routes(() => current),
    ])
  }

  it('saves the amount with the contract’s If-Match, and «Vertrag bestätigen» waits for it', async () => {
    const backend = backendThatSaves()
    renderPage()
    const deposit = await fields()
    await waitFor(() => expect(confirmButton()).toBeEnabled())

    fireEvent.change(amountIn(deposit), { target: { value: '3000' } })
    expect(confirmButton()).toBeDisabled()
    await waitFor(() => expect(backend.callsTo(CONTRACT, 'PATCH')).toHaveLength(1), { timeout: 2000 })
    const [call] = backend.callsTo(CONTRACT, 'PATCH')
    expect(call.headers.get('If-Match')).toBe('3')
    expect(call.body).toEqual({ depositAmount: '3000' })
    await waitFor(() => expect(confirmButton()).toBeEnabled())
  })

  it('takes the amount off when it is emptied or typed as 0', async () => {
    const withDeposit = { ...PENDING, depositAmount: '3000.00', depositDueDate: '2099-01-15' } as SalesContractRead
    const bodies: unknown[] = []
    installFakeBackend([
      {
        method: 'PATCH',
        match: CONTRACT,
        handler: (req) => {
          bodies.push(req.body)
          return { ...withDeposit, depositAmount: null, depositDueDate: null, version: 4 }
        },
      },
      ...routes(() => withDeposit),
    ])
    renderPage()
    const deposit = await fields()
    expect(amountIn(deposit).value).toContain("3'000")
    expect(dueDayIn(deposit).value).toBe('15.01.2099')

    fireEvent.change(amountIn(deposit), { target: { value: '0' } })
    await waitFor(() => expect(bodies).toEqual([{ depositAmount: null }]), { timeout: 2000 })
    // The day goes with the amount, as the server answers.
    await waitFor(() => expect(dueDayIn(deposit).value).toBe(''))
    expect(amountIn(deposit).value).toBe('')
  })

  it('saves the due day when the field is left, and «Vertrag bestätigen» waits for it', async () => {
    const backend = backendThatSaves()
    renderPage()
    const deposit = await fields()
    fireEvent.change(amountIn(deposit), { target: { value: '3000' } })
    await waitFor(() => expect(backend.callsTo(CONTRACT, 'PATCH')).toHaveLength(1), { timeout: 2000 })
    await waitFor(() => expect(confirmButton()).toBeEnabled())

    // A day corrected before the field is left is never sent (KAN-1045).
    for (const typed of ['16.01.2099', '1.01.2099', '15.01.2099']) fireEvent.change(dueDayIn(deposit), { target: { value: typed } })
    expect(backend.callsTo(CONTRACT, 'PATCH')).toHaveLength(1)
    fireEvent.blur(dueDayIn(deposit))
    expect(confirmButton()).toBeDisabled()
    await waitFor(() => expect(backend.callsTo(CONTRACT, 'PATCH')).toHaveLength(2))
    expect(backend.callsTo(CONTRACT, 'PATCH')[1].body).toEqual({ depositDueDate: '2099-01-15' })
    await waitFor(() => expect(confirmButton()).toBeEnabled())
  })

  it('a due day that cannot be read is refused at the field, and «Vertrag bestätigen» goes back to it (KAN-1045)', async () => {
    const user = userEvent.setup()
    const saved = { ...PENDING, depositAmount: '3000.00', depositDueDate: '2099-01-15' } as SalesContractRead
    const backend = installFakeBackend(routes(() => saved))
    renderPage()
    const deposit = await fields()
    await waitFor(() => expect(confirmButton()).toBeEnabled())
    await user.clear(dueDayIn(deposit))
    await user.type(dueDayIn(deposit), '31.02.2099')
    await user.click(confirmButton())
    expect(deposit.getByRole('alert')).toHaveTextContent(tr('common.dateInput.invalid'))
    expect(dueDayIn(deposit)).toHaveFocus()
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(backend.callsTo(CONTRACT, 'PATCH')).toHaveLength(0)
  })

  it('sends an amount still waiting with the day, never the day alone', async () => {
    const backend = backendThatSaves()
    renderPage()
    const deposit = await fields()
    fireEvent.change(amountIn(deposit), { target: { value: '3000' } })
    enterDate(dueDayIn(deposit), '2099-01-15')
    await waitFor(() => expect(backend.callsTo(CONTRACT, 'PATCH').length).toBeGreaterThan(0))
    expect(backend.callsTo(CONTRACT, 'PATCH')[0].body).toEqual({ depositAmount: '3000', depositDueDate: '2099-01-15' })
    await waitFor(() => expect(confirmButton()).toBeEnabled(), { timeout: 2000 })
  })

  it('says beside the field that a due day needs an amount, and sends nothing', async () => {
    const backend = backendThatSaves()
    renderPage()
    const deposit = await fields()
    enterDate(dueDayIn(deposit), '2099-01-15')
    expect(await deposit.findByText(tr('apiRefusal.reasons.deposit_due_date_without_amount'))).toBeInTheDocument()
    // «Vertrag bestätigen» says the same, not that it is being saved, until the day is taken out.
    expect(await confirmReason()).toBe(tr('apiRefusal.reasons.deposit_due_date_without_amount'))
    expect(backend.callsTo(CONTRACT, 'PATCH')).toHaveLength(0)
    enterDate(dueDayIn(deposit), '')
    await waitFor(() => expect(confirmButton()).toBeEnabled())
  })

  it.each([
    'contractDetail.deposit.amount',
    'offerWorkspace.pricing.manualBasePrice',
    'offerWorkspace.pricing.discountValue',
    'offerWorkspace.leasing.termMonths',
  ])('names a figure that is not saved, never a save under way (%s)', async (key) => {
    const backend = backendThatSaves()
    renderPage()
    await fields()
    await waitFor(() => expect(confirmButton()).toBeEnabled())
    const field = screen.getByRole('textbox', { name: tr(key) })

    fireEvent.change(field, { target: { value: '-5' } })
    expect(await confirmReason()).toBe(tr('offerWorkspace.continueDisabled.heldFigure'))
    expect(backend.callsTo(CONTRACT, 'PATCH')).toHaveLength(0)

    // Corrected, it is on its way: only now is something being saved.
    fireEvent.change(field, { target: { value: '5' } })
    expect(await confirmReason()).toBe(tr('contractDetail.actions.confirmDisabledReasonSaving'))
    await waitFor(() => expect(confirmButton()).toBeEnabled(), { timeout: 2000 })
  })

  it('a contract text that cannot print holds the signing beside the deposit, each with its own reason (KAN-1329)', async () => {
    const missing = { slot: 'general_terms', code: null, text: null, chosenCode: null, chosenUnavailable: false, choices: [] }
    const backend = installFakeBackend([
      { match: /^\/sales\/contracts\/k1\/terms$/, handler: () => ({ contractId: 'k1', terms: [missing] }) },
      ...routes(() => PENDING),
    ])
    renderPage()
    const deposit = await fields()
    const generate = () => screen.getByRole('button', { name: tr('salesDocuments.generate') })
    await waitFor(async () => expect(await confirmReason()).toBe(tr('contractDetail.terms.confirmBlocked')))
    expect(generate()).toBeDisabled()
    expect(within(screen.getByTestId('contract-missing')).getByText(tr('contractDetail.missing.terms'))).toBeInTheDocument()

    // What the seller typed here and can correct is named first; corrected, the text still holds it.
    enterDate(dueDayIn(deposit), '2099-01-15')
    await waitFor(async () => expect(await confirmReason()).toBe(tr('apiRefusal.reasons.deposit_due_date_without_amount')))
    enterDate(dueDayIn(deposit), '')
    await waitFor(async () => expect(await confirmReason()).toBe(tr('contractDetail.terms.confirmBlocked')))
    expect(generate()).toBeDisabled()
    expect(backend.callsTo(CONTRACT, 'PATCH')).toHaveLength(0)
  })

  it('a discount refused as higher than its price is said as that, on a contract with a deposit too (KAN-1328)', async () => {
    const saved = { ...PENDING, depositAmount: '3000.00', discountType: 'amount', discountValue: '100.00' } as SalesContractRead
    installFakeBackend([
      { method: 'PATCH', match: CONTRACT, handler: () => refusal({ reason: 'discount_exceeds_price', maximum: '40000.00' }) },
      ...routes(() => saved),
    ])
    renderPage()
    await fields()
    fireEvent.change(screen.getByRole('textbox', { name: tr('offerWorkspace.pricing.discountValue') }), { target: { value: '45000' } })
    expect(await screen.findByText(/^Der Rabatt ist höher als der Preis/, undefined, { timeout: 2000 })).toBeInTheDocument()
    expect(screen.queryByText(tr('contractDetail.errors.editRefused.generic'))).toBeNull()
  })

  it('is not shown where nothing is left to pay', async () => {
    for (const payable of ['0.00', '-500.00', null]) {
      installFakeBackend(routes(() => ({ ...PENDING, payable }) as SalesContractRead))
      renderPage()
      await screen.findByTestId('contract-edit')
      expect(screen.queryByTestId('deal-deposit')).toBeNull()
      cleanup()
    }
  })

  it('says beside the field which amount it is: the garage’s, not the leasing’s (H-1a)', async () => {
    installFakeBackend(routes(() => PENDING))
    renderPage()
    const deposit = await fields()
    expect(amountIn(deposit)).toHaveAccessibleDescription(tr('contractDetail.deposit.amountHint'))
    // The leasing down payment stays a field of its own.
    expect(
      (screen.getByRole('textbox', { name: tr('offerWorkspace.leasing.downPayment') }) as HTMLInputElement).value,
    ).toContain("5'000")
  })

  /** As the server judges a deposit: whole, whichever of the two figures was sent. */
  function backendThatJudges(saved: Partial<SalesContractRead> = {}, answersAfter?: Promise<void>) {
    let current = { ...PENDING, ...saved } as SalesContractRead
    const backend = installFakeBackend([
      {
        method: 'PATCH',
        match: CONTRACT,
        handler: async (req) => {
          await answersAfter
          const next = { ...current, ...(req.body as object), version: current.version + 1 } as SalesContractRead
          next.payable = next.manualBasePrice ?? null
          const { depositAmount, depositDueDate: dueDate, payable } = next
          if (dueDate && !depositAmount) return refusal({ reason: 'deposit_due_date_without_amount' })
          if (Number(depositAmount) > Number(payable)) return refusal({ reason: 'deposit_above_payable', depositAmount: depositAmount ?? null, payable })
          if (dueDate && dueDate < '2026-12-01') return refusal({ reason: 'deposit_due_date_past', dueDate })
          return (current = next)
        },
      },
      ...routes(() => current),
    ])
    return { saved: () => current, sent: () => backend.callsTo(CONTRACT, 'PATCH').map((call) => call.body) }
  }
  const TOO_HIGH = /^Die Anzahlung \(CHF\s60'000\.00\) ist höher als «Zu bezahlen» \(CHF\s52'000\.00\)/
  const PAST = tr('apiRefusal.reasons.deposit_due_date_past', { date: '15.01.2020' })
  /** The sentence stands at the field, not above the editors, where it was out of view. */
  const saidAt = async (input: () => HTMLInputElement, said: string | RegExp) => {
    await waitFor(() => expect(input()).toBeInvalid(), { timeout: 2000 })
    const [error] = within(screen.getByTestId('contract-edit')).getAllByText(said)
    expect(input().getAttribute('aria-describedby')?.split(' ')).toContain(error.id)
    expect(within(screen.getByTestId('contract-edit')).getAllByText(said)).toHaveLength(1)
    expect(screen.queryByText(/english/)).toBeNull()
  }

  it('says a refused amount at its field and keeps what was typed, until it is corrected', async () => {
    const backend = backendThatJudges({ depositAmount: '3000.00' })
    renderPage()
    const deposit = await fields()
    fireEvent.change(amountIn(deposit), { target: { value: '60000' } })
    await saidAt(() => amountIn(deposit), TOO_HIGH)
    expect(amountIn(deposit).value).toContain("60'000")
    // Nothing is signed over it (ADR-063), and it is not sent again by itself.
    expect(await confirmReason()).toMatch(TOO_HIGH)
    expect(backend.sent()).toEqual([{ depositAmount: '60000' }])

    fireEvent.change(amountIn(deposit), { target: { value: '6000' } })
    expect(screen.queryByText(TOO_HIGH)).toBeNull()
    await waitFor(() => expect(confirmButton()).toBeEnabled(), { timeout: 2000 })
    expect(backend.sent()).toEqual([{ depositAmount: '60000' }, { depositAmount: '6000' }])
  })

  it('sends a refused amount again once the price it was above is corrected', async () => {
    const backend = backendThatJudges()
    renderPage()
    const deposit = await fields()
    fireEvent.change(amountIn(deposit), { target: { value: '60000' } })
    await saidAt(() => amountIn(deposit), TOO_HIGH)

    fireEvent.change(screen.getByRole('textbox', { name: tr('offerWorkspace.pricing.manualBasePrice') }), { target: { value: '70000' } })
    await waitFor(() => expect(backend.saved().depositAmount).toBe('60000'), { timeout: 3000 })
    await waitFor(() => expect(confirmButton()).toBeEnabled(), { timeout: 2000 })
    expect(screen.queryByText(TOO_HIGH)).toBeNull()
  })

  it('says a refused due day at its field and keeps it; the amount entered with it is saved', async () => {
    const backend = backendThatJudges()
    renderPage()
    const deposit = await fields()
    fireEvent.change(amountIn(deposit), { target: { value: '3000' } })
    enterDate(dueDayIn(deposit), '2020-01-15')
    await saidAt(() => dueDayIn(deposit), PAST)
    expect(dueDayIn(deposit)).toHaveValue('15.01.2020')
    await waitFor(() => expect(backend.saved().depositAmount).toBe('3000'))
    expect(await confirmReason()).toBe(PAST)

    enterDate(dueDayIn(deposit), '2099-01-15')
    await waitFor(() => expect(confirmButton()).toBeEnabled(), { timeout: 2000 })
    expect(backend.saved()).toMatchObject({ depositAmount: '3000', depositDueDate: '2099-01-15' })
    expect(screen.queryByText(PAST)).toBeNull()
  })

  it('keeps the due day entered with a refused amount, and sends it with the corrected one', async () => {
    const backend = backendThatJudges()
    renderPage()
    const deposit = await fields()
    fireEvent.change(amountIn(deposit), { target: { value: '60000' } })
    enterDate(dueDayIn(deposit), '2099-01-15')
    await saidAt(() => amountIn(deposit), TOO_HIGH)
    expect(dueDayIn(deposit)).toHaveValue('15.01.2099')
    expect(dueDayIn(deposit)).toBeValid()

    fireEvent.change(amountIn(deposit), { target: { value: '6000' } })
    await waitFor(() => expect(confirmButton()).toBeEnabled(), { timeout: 2000 })
    expect(backend.sent().at(-1)).toEqual({ depositAmount: '6000', depositDueDate: '2099-01-15' })
  })

  it('a due day entered while the amount is still being saved waits for the corrected one', async () => {
    let answer = () => {}
    const backend = backendThatJudges({}, new Promise((resolve) => { answer = resolve }))
    renderPage()
    const deposit = await fields()
    fireEvent.change(amountIn(deposit), { target: { value: '60000' } })
    await waitFor(() => expect(backend.sent()).toEqual([{ depositAmount: '60000' }]), { timeout: 2000 })
    enterDate(dueDayIn(deposit), '2099-01-15')
    answer()
    await saidAt(() => amountIn(deposit), TOO_HIGH)
    await waitFor(() => expect(backend.sent()).toEqual([{ depositAmount: '60000' }, { depositDueDate: '2099-01-15' }]))

    fireEvent.change(amountIn(deposit), { target: { value: '6000' } })
    await waitFor(() => expect(confirmButton()).toBeEnabled(), { timeout: 3000 })
    expect(backend.sent().at(-1)).toEqual({ depositAmount: '6000', depositDueDate: '2099-01-15' })
    expect(dueDayIn(deposit)).toBeValid()
  })

  it('a due day entered after the amount was refused is not sent alone: it goes with the corrected one', async () => {
    const backend = backendThatJudges()
    renderPage()
    const deposit = await fields()
    fireEvent.change(amountIn(deposit), { target: { value: '60000' } })
    await saidAt(() => amountIn(deposit), TOO_HIGH)
    enterDate(dueDayIn(deposit), '2099-01-15')
    fireEvent.change(amountIn(deposit), { target: { value: '6000' } })
    await waitFor(() => expect(confirmButton()).toBeEnabled(), { timeout: 2000 })
    expect(backend.sent()).toEqual([{ depositAmount: '60000' }, { depositAmount: '6000', depositDueDate: '2099-01-15' }])
    expect(dueDayIn(deposit)).toBeValid()
  })

  it('a refused amount leaves «Fahrzeug im Lager geändert» usable: the new price may let it through', async () => {
    backendThatJudges({ vehicleChangedAt: '2026-12-10T08:00:00Z', vehicleChangedFields: ['listPrice'] })
    renderPage()
    const deposit = await fields()
    fireEvent.change(amountIn(deposit), { target: { value: '60000' } })
    await saidAt(() => amountIn(deposit), TOO_HIGH)
    for (const action of ['refresh', 'dismiss']) {
      const button = () => screen.getByRole('button', { name: tr(`offerWorkspace.vehicleChanged.${action}`) })
      await waitFor(() => expect(button()).toBeEnabled())
    }
  })

  it('an amount refused over the saved due day, passed since, stays typed until the day is new', async () => {
    const backend = backendThatJudges({ depositAmount: '3000.00', depositDueDate: '2020-01-15' })
    renderPage()
    const deposit = await fields()
    fireEvent.change(amountIn(deposit), { target: { value: '4000' } })
    await saidAt(() => dueDayIn(deposit), PAST)
    expect(amountIn(deposit).value).toContain("4'000")

    enterDate(dueDayIn(deposit), '2099-01-15')
    await waitFor(() => expect(confirmButton()).toBeEnabled(), { timeout: 2000 })
    expect(backend.sent().at(-1)).toEqual({ depositAmount: '4000', depositDueDate: '2099-01-15' })
    await waitFor(() => expect(amountIn(deposit).value).toContain("4'000"))
  })

  it('sends a due day that waited for a bad amount once the amount is the saved one again', async () => {
    const backend = backendThatJudges({ depositAmount: '5000.00' })
    renderPage()
    const deposit = await fields()
    await waitFor(() => expect(confirmButton()).toBeEnabled())
    fireEvent.change(amountIn(deposit), { target: { value: '-5000' } })
    enterDate(dueDayIn(deposit), '2099-01-15')
    expect(backend.sent()).toEqual([])

    fireEvent.change(amountIn(deposit), { target: { value: '5000' } })
    await waitFor(() => expect(confirmButton()).toBeEnabled(), { timeout: 2000 })
    expect(backend.sent()).toEqual([{ depositDueDate: '2099-01-15' }])
  })

  it('says a confirmation refused over the deposit', async () => {
    const user = userEvent.setup()
    installFakeBackend([
      {
        method: 'POST',
        match: /^\/sales\/contracts\/k1\/confirm$/,
        handler: () => refusal({ reason: 'deposit_due_date_past', dueDate: '2026-12-01' }),
      },
      ...routes(() => ({ ...PENDING, depositAmount: '3000.00', depositDueDate: '2026-12-01' }) as SalesContractRead),
    ])
    renderPage()
    await waitFor(() => expect(confirmButton()).toBeEnabled())
    await user.click(confirmButton())
    const dialog = within(await screen.findByRole('dialog'))
    await user.click(dialog.getByRole('button', { name: tr('contractDetail.confirmDialog.submit') }))
    expect(await screen.findByText(tr('apiRefusal.reasons.deposit_due_date_past', { date: '01.12.2026' }))).toBeInTheDocument()
  })
})

describe('ContractDetailPage — the deposit in the region «Übergabe» (KAN-1376, H-1b, H-4)', () => {
  it('shows the signed amount and its due day, and marks a day that has passed', async () => {
    const signed = { ...SIGNED, depositAmount: '3000.00', depositDueDate: '2026-12-15' } as SalesContractRead
    installFakeBackend(routes(() => signed, () => ({ ...HANDOVER, depositAgreed: true, depositAmount: '3000.00', depositDueDate: '2026-12-15', depositOverdue: true })))
    renderPage()
    const shown = within(await (await region()).findByTestId('handover-deposit'))
    expect(shown.getByText(/^Anzahlung CHF\s3'000\.00, zahlbar bis 15\.12\.2026$/)).toBeInTheDocument()
    expect(shown.getByText(tr('contractDetail.deposit.overdue'))).toBeInTheDocument()
    expect(shown.queryByText(/nach Vertragsabschluss/)).toBeNull()
    // The pending contract's own field is gone with the signature.
    expect(screen.queryByTestId('deal-deposit')).toBeNull()
  })

  it('shows an amount agreed after signing with its day and who, beside the signed one', async () => {
    const signed = { ...SIGNED, depositAmount: '3000.00', depositDueDate: null } as SalesContractRead
    installFakeBackend(
      routes(() => signed, () => ({
        ...HANDOVER, depositAgreed: true, depositAmount: '5000.00', depositDueDate: '2099-01-15',
        depositAgreedAt: '2026-12-20T12:00:00Z', depositAgreedByLabel: 'Sara Seller',
      })),
    )
    renderPage()
    const shown = within(await (await region()).findByTestId('handover-deposit'))
    expect(shown.getByText(/^Anzahlung CHF\s5'000\.00, zahlbar bis 15\.01\.2099$/)).toBeInTheDocument()
    expect(shown.getByText('nach Vertragsabschluss vereinbart am 20.12.2026 von Sara Seller')).toBeInTheDocument()
    expect(shown.getByText(/^Im unterzeichneten Vertrag: CHF\s3'000\.00$/)).toBeInTheDocument()
    expect(shown.queryByText(tr('contractDetail.deposit.overdue'))).toBeNull()
  })

  it('agrees an amount after signing with the handover’s version; the appointment being typed stays', async () => {
    const user = userEvent.setup()
    const puts: FakeRequest[] = []
    let handover = HANDOVER
    installFakeBackend([
      {
        method: 'PUT',
        match: DEPOSIT,
        handler: (req) => {
          puts.push(req)
          handover = {
            ...HANDOVER, version: 3, depositAgreed: true, depositAmount: '4000.00', depositDueDate: '2099-01-15',
            depositAgreedAt: '2026-12-20T12:00:00Z', depositAgreedByLabel: 'Sara Seller',
          }
          return handover
        },
      },
      ...routes(() => SIGNED, () => handover),
    ])
    renderPage()
    const area = await region()
    const form = within(await area.findByTestId('handover-deposit'))
    expect(form.getByText(tr('contractDetail.deposit.none'))).toBeInTheDocument()
    enterDate(area.getByLabelText(tr('contractDetail.handover.date')), '2099-02-01')

    await user.type(amountIn(form), '4000')
    enterDate(dueDayIn(form), '2099-01-15')
    await user.click(form.getByRole('button', { name: tr('contractDetail.deposit.agree') }))
    await waitFor(() => expect(puts).toHaveLength(1))
    expect(puts[0].headers.get('If-Match')).toBe('2')
    expect(puts[0].body).toEqual({ depositAmount: '4000', depositDueDate: '2099-01-15' })
    expect(await form.findByText(/nach Vertragsabschluss vereinbart am 20\.12\.2026/)).toBeInTheDocument()
    expect(area.getByLabelText(tr('contractDetail.handover.date'))).toHaveValue('01.02.2099')
  })

  it('agrees nothing while the due day cannot be read (KAN-1045)', async () => {
    const user = userEvent.setup()
    const backend = installFakeBackend(routes(() => SIGNED, () => HANDOVER))
    renderPage()
    const form = within(await (await region()).findByTestId('handover-deposit'))
    await user.type(amountIn(form), '4000')
    await user.type(dueDayIn(form), '31.02.2099')
    await user.click(form.getByRole('button', { name: tr('contractDetail.deposit.agree') }))
    expect(form.getByRole('alert')).toHaveTextContent(tr('common.dateInput.invalid'))
    expect(dueDayIn(form)).toHaveFocus()
    expect(backend.callsTo(DEPOSIT, 'PUT')).toHaveLength(0)
  })

  it('sends nothing without an amount or without a change, and says so', async () => {
    const user = userEvent.setup()
    const signed = { ...SIGNED, depositAmount: '3000.00' } as SalesContractRead
    const backend = installFakeBackend(routes(() => signed, () => ({ ...HANDOVER, depositAgreed: true, depositAmount: '3000.00' })))
    renderPage()
    const form = within(await (await region()).findByTestId('handover-deposit'))
    await user.click(form.getByRole('button', { name: tr('contractDetail.deposit.agree') }))
    expect(form.getByText(tr('common.noChanges'))).toBeInTheDocument()
    await user.clear(amountIn(form))
    await user.click(form.getByRole('button', { name: tr('contractDetail.deposit.agree') }))
    expect(form.getByText(tr('contractDetail.deposit.amountMissing'))).toBeInTheDocument()
    expect(backend.callsTo(DEPOSIT, 'PUT')).toHaveLength(0)
  })

  it('says a refused agreement in the user’s language and keeps what was typed', async () => {
    const user = userEvent.setup()
    const signed = { ...SIGNED, depositAmount: '3000.00' } as SalesContractRead
    installFakeBackend([
      { method: 'PUT', match: DEPOSIT, handler: () => refusal({ reason: 'deposit_below_signed', signedAmount: '3000.00' }) },
      ...routes(() => signed, () => ({ ...HANDOVER, depositAgreed: true, depositAmount: '3000.00' })),
    ])
    renderPage()
    const form = within(await (await region()).findByTestId('handover-deposit'))
    await user.clear(amountIn(form))
    await user.type(amountIn(form), '1000')
    await user.click(form.getByRole('button', { name: tr('contractDetail.deposit.agree') }))
    expect(await form.findByText(/unterzeichneten Vertrag.*CHF\s3'000\.00/)).toBeInTheDocument()
    expect(amountIn(form).value).toContain("1'000")
  })

  it('shows nothing about a deposit where nothing is left to pay and none was agreed', async () => {
    installFakeBackend(routes(() => ({ ...SIGNED, payable: '0.00' }) as SalesContractRead))
    renderPage()
    await (await region()).findByText(tr('contractDetail.handover.noDate'))
    expect(screen.queryByTestId('handover-deposit')).toBeNull()
  })

  // The server sends a reader «ohne Preise» «Zu bezahlen» and the price, and withholds the amount.
  it('without prices: the due day and the mark, never an amount', async () => {
    const withheld = { ...SIGNED, depositAmount: null, depositDueDate: '2026-12-15' } as SalesContractRead
    installFakeBackend([
      READER,
      ...routes(() => withheld, () => ({ ...HANDOVER, depositAgreed: true, depositDueDate: '2026-12-15', depositOverdue: true })),
    ])
    renderPage()
    const shown = within(await (await region()).findByTestId('handover-deposit'))
    expect(shown.getByText('Anzahlung vereinbart, zahlbar bis 15.12.2026')).toBeInTheDocument()
    expect(shown.getByText(tr('contractDetail.deposit.overdue'))).toBeInTheDocument()
    expect(shown.queryByText(/CHF/)).toBeNull()
    expect(shown.queryByRole('button', { name: tr('contractDetail.deposit.agree') })).toBeNull()
  })

  it('without prices: a deposit without a due day is agreed all the same, and without one it says so', async () => {
    let handover: SalesContractHandoverRead = { ...HANDOVER, depositAgreed: true }
    installFakeBackend([READER, ...routes(() => SIGNED, () => handover)])
    renderPage()
    const shown = within(await (await region()).findByTestId('handover-deposit'))
    expect(shown.getByText('Anzahlung vereinbart')).toBeInTheDocument()
    expect(shown.queryByText(tr('contractDetail.deposit.none'))).toBeNull()

    cleanup()
    handover = HANDOVER
    renderPage()
    expect(await (await region()).findByText(tr('contractDetail.deposit.none'))).toBeInTheDocument()
  })

  it('an appointment and a deposit saved one right after the other both land', async () => {
    const user = userEvent.setup()
    let stored = { ...HANDOVER, version: 2 }
    const sent: (string | null)[] = []
    // As the server does: each save needs the version the last one left.
    const save = (change: (body: Record<string, unknown>) => Partial<SalesContractHandoverRead>) => async (request: FakeRequest) => {
      const ifMatch = request.headers.get('If-Match')
      sent.push(ifMatch)
      await new Promise((resolve) => setTimeout(resolve, 60))
      if (ifMatch !== String(stored.version)) return status(409, { error: { code: 'conflict', message: 'english', details: {} } })
      stored = { ...stored, ...change(request.body as Record<string, unknown>), version: stored.version + 1 }
      return stored
    }
    installFakeBackend([
      { method: 'PUT', match: DEPOSIT, handler: save((body) => ({ depositAmount: String(body.depositAmount), depositAgreed: true })) },
      { method: 'PUT', match: /^\/sales\/contracts\/k1\/handover$/, handler: save((body) => ({ deliveryDate: String(body.deliveryDate) })) },
      ...routes(() => SIGNED, () => stored),
    ])
    renderPage()
    const section = await region()
    const form = within(await section.findByTestId('handover-deposit'))
    await user.type(amountIn(form), '5000')
    enterDate(section.getByLabelText(tr('contractDetail.handover.date')), '2027-01-15')
    fireEvent.click(section.getByRole('button', { name: tr('common.save') }))
    fireEvent.click(form.getByRole('button', { name: tr('contractDetail.deposit.agree') }))
    await waitFor(() => expect(stored.version).toBe(4))
    expect(sent).toEqual(['2', '3'])
    expect(stored).toMatchObject({ deliveryDate: '2027-01-15', depositAmount: '5000' })
    expect(section.queryByText(tr('apiRefusal.staleVersion'))).toBeNull()
  })
})
