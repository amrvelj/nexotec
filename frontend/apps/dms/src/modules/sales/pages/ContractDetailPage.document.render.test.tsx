// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { cleanup, fireEvent, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend, status } from '../../../test/fakeBackend'
import type { SalesContractRead } from '../../../api/types'
import { openCancelDialog, submitCancelDialog } from '../test/cancelContract'
import { confirmInDialog } from '../test/confirmContract'
import { ContractDetailPage } from './ContractDetailPage'

// KAN-955 (Anto, 11.12.2026): «Vertrag bestätigen» writes the contract's document when it has none
// or its newest one says something else, so the page shows it at once; and (Anto, 15.12.2026) a car
// it would take into stock without brand or model is refused in the user's language, naming which car
// and where to complete it.

const CONTRACT = {
  id: 'k1', contractNumber: 'C-000002', offerNumber: null, status: 'pending', version: 3,
  contactId: 'cust-1', contactLabel: 'Ursula Vogt', vehicleSource: 'manual', vehicleLabel: 'Audi A4',
  grossPrice: '32000.00', tradeInValue: null, payable: null, margin: null, financing: null, signedAt: null,
} as unknown as SalesContractRead

const DOCUMENT = {
  id: 'd1', ownerType: 'contract', ownerId: 'k1', version: 1, correspondenceLanguage: 'de',
  renderedAt: '2026-12-25T10:00:00Z', renderedBy: 'u-1', lastDelivery: null,
}

const SIGNED_DOCUMENT = { ...DOCUMENT, id: 'd2', version: 2, renderedAt: '2026-12-26T10:00:00Z' }

function install(
  write: () => unknown,
  { before = [], after = [DOCUMENT], readAgain }: { before?: unknown[]; after?: unknown[]; readAgain?: () => unknown } = {},
) {
  let signed = false
  const list = () => ({ items: signed ? after : before, nextCursor: null })
  return installFakeBackend([
    { method: 'GET', match: /^\/sales\/contracts\/k1$/, handler: () => CONTRACT },
    // `readAgain` stands before a read after the signing: what it gives is the answer, the list otherwise.
    { method: 'GET', match: /^\/sales\/contracts\/k1\/documents$/, handler: async () => (signed && (await readAgain?.())) || list() },
    { method: 'GET', match: /^\/sales\/documents\/d[123]\/pdf$/, handler: () => ({}) },
    { method: 'GET', match: /^\/sales\/contracts\/k1\/versions$/, handler: () => ({ items: [] }) },
    {
      method: 'GET',
      match: /^\/sales\/contracts\/k1\/handover$/,
      handler: () => ({ contractId: 'k1', deliveryDate: null, deliveryTime: null, deliveryTentative: false, version: 0, updatedAt: null }),
    },
    // Any write leaves the contract signed: the confirmation itself, or an edit or a cancellation that came too late.
    ...(['POST', 'PATCH'] as const).map((method) => ({
      method,
      match: /^\/sales\/contracts\/k1(\/confirm|\/cancel)?$/,
      handler: () => {
        signed = true
        return write()
      },
    })),
  ])
}

function renderPage() {
  renderWithProviders(
    <Routes>
      <Route path="/sales/contracts/:id" element={<ContractDetailPage />} />
    </Routes>,
    { route: '/sales/contracts/k1' },
  )
}

async function confirmContract(first?: (user: ReturnType<typeof userEvent.setup>) => Promise<void>) {
  const user = userEvent.setup()
  renderPage()
  await first?.(user)
  await user.click(await screen.findByRole('button', { name: i18n.t('contractDetail.actions.confirm') }))
  await confirmInDialog(user)
}

const refusedWith = (details: Record<string, unknown>) => () =>
  status(422, { error: { code: 'unprocessable_entity', message: 'The API says it in English.', details } })

afterEach(async () => {
  cleanup()
  vi.restoreAllMocks()
  await i18n.changeLanguage('de')
})

describe('ContractDetailPage: the document written at the signing (KAN-955)', () => {
  it('shows the document the confirmation wrote, without a reload', async () => {
    const backend = install(() => ({ ...CONTRACT, status: 'confirmed', version: 4, signedAt: '2026-12-25T10:00:00Z' }))
    await confirmContract()

    await waitFor(() => expect(backend.callsTo(/\/k1\/documents$/, 'GET').length).toBeGreaterThan(1))
    expect((await screen.findAllByText(i18n.t('salesDocuments.documentNumber', { n: 1 }))).length).toBeGreaterThan(0)
  })

  // The contract changed after its document was printed (its price, or the delivery day the dialog
  // names): the signing printed it again, and «Senden» sends the version that is shown.
  it('turns from the outdated document to the one that says what was signed', async () => {
    const backend = install(() => ({ ...CONTRACT, status: 'confirmed', version: 4, signedAt: '2026-12-26T10:00:00Z' }), {
      before: [DOCUMENT],
      after: [SIGNED_DOCUMENT, DOCUMENT],
    })
    await confirmContract()

    await waitFor(() => expect(backend.callsTo(/\/documents\/d2\/pdf$/, 'GET').length).toBeGreaterThan(0))
    expect(backend.callsTo(/\/documents\/d1\/pdf$/, 'GET').length).toBeGreaterThan(0)
  })

  it('leaves an older version the user opened open', async () => {
    const backend = install(() => ({ ...CONTRACT, status: 'confirmed', version: 4, signedAt: '2026-12-27T10:00:00Z' }), {
      before: [SIGNED_DOCUMENT, DOCUMENT],
      after: [{ ...SIGNED_DOCUMENT, id: 'd3', version: 3 }, SIGNED_DOCUMENT, DOCUMENT],
    })
    await confirmContract(async (user) => {
      await user.click(await screen.findByRole('button', { name: new RegExp(`^${i18n.t('salesDocuments.documentNumber', { n: 1 })}`) }))
      await waitFor(() => expect(backend.callsTo(/\/documents\/d1\/pdf$/, 'GET').length).toBeGreaterThan(0))
    })

    expect(await screen.findByText(i18n.t('salesDocuments.documentNumber', { n: 3 }))).toBeInTheDocument()
    expect(backend.callsTo(/\/documents\/d3\/pdf$/, 'GET')).toHaveLength(0)
  })

  // Until the list has been read again, version 1 is all the page knows, and the signing may have
  // replaced it: nothing is sent from a list that is not current.
  describe('«Senden» after the signing', () => {
    const SIGNED = () => ({ ...CONTRACT, status: 'confirmed', version: 4, signedAt: '2026-12-26T10:00:00Z' })
    const versions = { before: [DOCUMENT], after: [SIGNED_DOCUMENT, DOCUMENT] }
    const send = () => screen.findByRole('button', { name: i18n.t('salesDocuments.send.action') })
    const sendable = async () => {
      expect(await send()).toBeEnabled()
    }

    it('waits for the list to be read again', async () => {
      let answer = () => {}
      const answered = new Promise<void>((resolve) => (answer = resolve))
      const backend = install(SIGNED, { ...versions, readAgain: () => answered })
      await confirmContract(sendable)

      await waitFor(() => expect(backend.callsTo(/\/k1\/documents$/, 'GET').length).toBeGreaterThan(1))
      expect(await send()).toBeDisabled()

      answer()
      await waitFor(async () => expect(await send()).toBeEnabled())
      expect(backend.callsTo(/\/documents\/d2\/pdf$/, 'GET').length).toBeGreaterThan(0)
    })

    it('stays off when that read fails, says so, and comes back with the list', async () => {
      let failing = true
      const backend = install(SIGNED, {
        ...versions,
        readAgain: () => (failing ? status(500, { error: { code: 'internal', message: 'The API says it in English.' } }) : null),
      })
      await confirmContract(sendable)

      const said = await screen.findByText(i18n.t('salesDocuments.errors.listFailed'))
      expect(await send()).toBeDisabled()

      failing = false
      await userEvent.click(screen.getByRole('button', { name: i18n.t('common.retry') }))
      await waitFor(async () => expect(await send()).toBeEnabled())
      expect(said).not.toBeInTheDocument()
      expect(backend.callsTo(/\/documents\/d2\/pdf$/, 'GET').length).toBeGreaterThan(0)
    })

    // Signed all the same: a colleague was faster, or the answer never came. Whatever this page
    // hears back, the document of that signing is the one to send.
    const elsewhere = (code: number, details: Record<string, unknown>) => () =>
      status(code, { error: { code: 'x', message: 'The API says it in English.', details } })
    const sendsTheSignedDocument = async (backend: ReturnType<typeof install>) => {
      await waitFor(() => expect(backend.callsTo(/\/documents\/d2\/pdf$/, 'GET').length).toBeGreaterThan(0))
      await waitFor(async () => expect(await send()).toBeEnabled())
    }

    it.each([
      ['refused, a colleague having signed', elsewhere(409, { currentVersion: 4, ifMatchVersion: 3 }), 'contractDetail.errors.confirmRefused.staleVersion'],
      ['whose answer is lost', elsewhere(502, {}), 'contractDetail.errors.confirmRefused.generic'],
    ])('sends the new document after a confirmation %s', async (_outcome, answer, key) => {
      const backend = install(answer, versions)
      await confirmContract(sendable)

      expect(await screen.findByText(i18n.t(key))).toBeInTheDocument()
      await sendsTheSignedDocument(backend)
    })

    type User = ReturnType<typeof userEvent.setup>
    const takeOver = async (user: User) => {
      await user.click(screen.getByRole('button', { name: i18n.t('common.moreActions') }))
      await user.click(await screen.findByRole('menuitem', { name: new RegExp(i18n.t('dealOwner.takeOver')) }))
    }
    // KAN-1330: «Stornieren …» asks for its reason in a dialog.
    const cancel = async (user: User) =>
      submitCancelDialog(user, await openCancelDialog(user, CONTRACT.contractNumber), 'Kunde storniert.')

    it.each([
      ['an edit', takeOver, elsewhere(409, { reason: 'contract_not_pending', status: 'confirmed' }), 'apiRefusal.reasons.contract_not_pending'],
      ['a cancellation', cancel, elsewhere(409, { currentVersion: 4, ifMatchVersion: 3 }), 'contractDetail.errors.cancelRefused.staleVersion'],
    ])('sends the new document after %s refused, a colleague having signed', async (_what, act, answer, key) => {
      const backend = install(answer, versions)
      const user = userEvent.setup()
      renderPage()
      await sendable()
      await act(user)

      expect(await screen.findByText(i18n.t(key))).toBeInTheDocument()
      await sendsTheSignedDocument(backend)
    })
  })

  it.each([
    ['configuration_needs_brand_and_model', { fields: ['modelGroupName'] }, 'contractDetail.errors.confirmRefused.vehicleNeedsModel'],
    ['trade_in_needs_brand_and_model', { fields: ['modelGroupName'] }, 'apiRefusal.reasons.trade_in_needs_brand_and_model'],
  ])('a confirmation refused with %s names the car and what to complete', async (reason, details, key) => {
    await i18n.changeLanguage('fr')
    install(refusedWith({ reason, ...details }))
    await confirmContract()

    expect(await screen.findByText(i18n.t(key))).toBeInTheDocument()
    expect(screen.queryByText('The API says it in English.')).not.toBeInTheDocument()
  })

  it('a document that cannot be printed names the placeholder nobody can fill (A-RULE-4)', async () => {
    install(
      refusedWith({ reason: 'standard_text_placeholder_unresolved', placeholders: [{ token: 'user.full_name', problem: 'no_value' }] }),
    )
    await confirmContract()

    expect(await screen.findByText(/user\.full_name/)).toBeInTheDocument()
    expect(screen.queryByText(i18n.t('contractDetail.errors.confirmRefused.generic'))).not.toBeInTheDocument()
  })
})

// The same rule as signing (ADR-063): a document printed now would not say what is typed.
describe('ContractDetailPage: a signing the page learns of late (KAN-955)', () => {
  const PRICED = { ...CONTRACT, vehicleSnapshotFrozenAt: '2026-12-25T10:00:00Z', manualBasePrice: '32000.00', basePrice: '32000.00', listPrice: '32000.00', payable: '32000.00' }
  const SIGNED = { ...PRICED, status: 'confirmed', version: 4, signedAt: '2026-12-26T10:00:00Z' }
  const OPTION = {
    id: 'li-1', kind: 'factory_option', code: 'LED', label: 'LED-Scheinwerfer', unitPrice: '800.00', quantity: 1, included: true,
    discountType: null, discountValue: null, discountResolvedAmount: null, discountSuppressedReason: null, position: 0,
  }
  const send = () => screen.findByRole('button', { name: i18n.t('salesDocuments.send.action') })
  const listed = (version: number) => screen.findAllByText(i18n.t('salesDocuments.documentNumber', { n: version }))

  it('an option changed after a colleague signed: his document is listed, and the one «Senden» takes', async () => {
    let signed = false
    const backend = installFakeBackend([
      { method: 'GET', match: /^\/sales\/contracts\/k1$/, handler: () => (signed ? SIGNED : PRICED) },
      { method: 'GET', match: /^\/sales\/contracts\/k1\/documents$/, handler: () => ({ items: signed ? [SIGNED_DOCUMENT, DOCUMENT] : [DOCUMENT], nextCursor: null }) },
      { method: 'GET', match: /^\/sales\/documents\/d[12]\/pdf$/, handler: () => ({}) },
      { method: 'GET', match: /^\/sales\/contracts\/k1\/versions$/, handler: () => ({ items: [] }) },
      { method: 'GET', match: /^\/sales\/contracts\/k1\/line-items$/, handler: () => ({ items: [OPTION] }) },
      {
        method: 'PUT',
        match: /^\/sales\/contracts\/k1\/line-items$/,
        handler: () => {
          signed = true
          return status(409, { error: { code: 'conflict', message: 'stale', details: { currentVersion: 4, ifMatchVersion: 3 } } })
        },
      },
    ])
    const user = userEvent.setup()
    renderPage()
    expect(await send()).toBeEnabled()
    await user.click(await screen.findByRole('checkbox', { name: OPTION.label }))

    expect((await listed(2)).length).toBeGreaterThan(0)
    await waitFor(() => expect(backend.callsTo(/\/documents\/d2\/pdf$/, 'GET').length).toBeGreaterThan(0))
  })

  it('a first list still on its way when the contract is signed is not taken for the new one', async () => {
    let answerFirst = () => {}
    const slow = new Promise<void>((resolve) => (answerFirst = resolve))
    let signed = false
    let reads = 0
    installFakeBackend([
      { method: 'GET', match: /^\/sales\/contracts\/k1$/, handler: () => (signed ? SIGNED : CONTRACT) },
      {
        method: 'GET',
        match: /^\/sales\/contracts\/k1\/documents$/,
        handler: async () => {
          const items = signed ? [SIGNED_DOCUMENT, DOCUMENT] : [DOCUMENT]
          reads += 1
          if (reads === 1) await slow
          return { items, nextCursor: null }
        },
      },
      { method: 'GET', match: /^\/sales\/documents\/d[12]\/pdf$/, handler: () => ({}) },
      { method: 'GET', match: /^\/sales\/contracts\/k1\/versions$/, handler: () => ({ items: [] }) },
      {
        method: 'POST',
        match: /^\/sales\/contracts\/k1\/confirm$/,
        handler: () => {
          signed = true
          return SIGNED
        },
      },
    ])
    await confirmContract()
    await waitFor(() => expect(signed).toBe(true))
    answerFirst()

    expect((await listed(2)).length).toBeGreaterThan(0)
    expect(await send()).toBeEnabled()
  })
})

describe('ContractDetailPage: «Dokument erzeugen» on a pending contract waits for what is typed (KAN-955)', () => {
  const generate = () => screen.getByRole('button', { name: i18n.t('salesDocuments.generate') })
  const TRADE_IN = { tradeInLabel: 'Opel Corsa', tradeInVin: 'WVWZZZ1KZAW133100', tradeInValue: '6500.00' }

  async function open() {
    let current = { ...CONTRACT, ...TRADE_IN, vehicleSnapshotFrozenAt: '2026-12-01T08:00:00Z', manualBasePrice: '32000.00', containers: [] }
    const backend = installFakeBackend([
      {
        method: 'PATCH',
        match: /^\/sales\/contracts\/k1$/,
        handler: (req) => (current = { ...current, ...(req.body as object), version: current.version + 1 }),
      },
      { method: 'GET', match: /^\/sales\/contracts\/k1$/, handler: () => current },
      { method: 'GET', match: /^\/sales\/contracts\/k1\/(documents|versions|line-items)$/, handler: () => ({ items: [], nextCursor: null }) },
      { match: /^\/integrations\/capabilities\//, handler: () => ({ capabilityCode: 'x', granted: false }) },
    ])
    renderPage()
    await screen.findByTestId('contract-edit')
    expect(generate()).toBeEnabled()
    return backend
  }
  /** The sentence stands under the button, and a press prints nothing. */
  const waitsFor = (backend: Awaited<ReturnType<typeof open>>, key: string) => {
    expect(generate()).toBeDisabled()
    expect(screen.getByText(i18n.t(key))).toBeInTheDocument()
    fireEvent.click(generate())
    expect(backend.callsTo(/\/documents$/, 'POST')).toHaveLength(0)
  }

  it('a price: named while it cannot be saved, then until it is saved', async () => {
    const backend = await open()
    const price = screen.getByRole('textbox', { name: i18n.t('offerWorkspace.pricing.manualBasePrice') })
    fireEvent.change(price, { target: { value: '-5' } })
    waitsFor(backend, 'offerWorkspace.continueDisabled.heldFigure')
    fireEvent.change(price, { target: { value: '31000' } })
    waitsFor(backend, 'contractDetail.actions.confirmDisabledReasonSaving')

    await waitFor(() => expect(generate()).toBeEnabled(), { timeout: 2000 })
    expect(backend.callsTo(/\/k1$/, 'PATCH')).toHaveLength(1)
    expect(screen.queryByText(i18n.t('contractDetail.actions.confirmDisabledReasonSaving'))).toBeNull()
  })

  it('a trade-in: until its form is saved or cancelled', async () => {
    const user = userEvent.setup()
    const backend = await open()
    await user.click(screen.getByRole('button', { name: i18n.t('offerWorkspace.tradeIn.change') }))
    fireEvent.change(screen.getByLabelText(i18n.t('offerWorkspace.tradeIn.value')), { target: { value: '7000' } })
    waitsFor(backend, 'offerWorkspace.tradeIn.unsaved')

    await user.click(screen.getByRole('button', { name: i18n.t('common.cancel') }))
    expect(generate()).toBeEnabled()
  })
})
