// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { cleanup, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend, status, type FakeRequest } from '../../../test/fakeBackend'
import type { SalesContractRead, SalesContractTermRead } from '../../../api/types'
import { openCancelDialog } from '../test/cancelContract'
import { ContractDetailPage } from './ContractDetailPage'

// KAN-1329 slice B (Anto, 2026-12-22, option A): while a contract is pending the seller picks one
// warranty and one payment line and reads what will print; the reservation of ownership and the
// general terms are fixed; a signed contract shows the words it was signed with.

const PENDING = {
  id: 'k1',
  contractNumber: 'C-000001',
  offerNumber: null,
  status: 'pending',
  version: 4,
  contactId: null,
  contactLabel: null,
  vehicleSource: 'manual',
  vehicleLabel: 'Seat Leon',
  // Priced without inputs: the texts are the seller's on such a contract too.
  vehicleSnapshotFrozenAt: null,
  grossPrice: '32000.00',
  payable: '32000.00',
  isInvoiceable: true,
  isLegacy: false,
  warrantyTextCode: null,
  paymentTextCode: null,
} as unknown as SalesContractRead

const choice = (code: string, title: string, text: string | null, isDefault: boolean, isSample = true) => ({
  code, titles: { de: title, fr: `${title} (fr)` }, text, isDefault, isSample,
})
const WARRANTY: SalesContractTermRead = {
  slot: 'warranty', code: 'w.none', text: 'Ohne Garantie verkauft.', chosenCode: null, chosenUnavailable: false,
  choices: [choice('w.none', 'Ab Platz', 'Ohne Garantie verkauft.', true), choice('w.12', '12 Monate Garantie', 'Zwölf Monate.', false)],
}
const PAYMENT: SalesContractTermRead = {
  slot: 'payment', code: 'p.handover', text: 'Bei der Übergabe fällig.', chosenCode: null, chosenUnavailable: false,
  choices: [choice('p.handover', 'Bei Übergabe', 'Bei der Übergabe fällig.', true, false)],
}
const RETENTION: SalesContractTermRead = {
  slot: 'title_retention', code: 't.std', text: 'Bleibt Eigentum der Garage Muster AG.', chosenCode: null,
  chosenUnavailable: false, choices: [choice('t.std', 'Eigentumsvorbehalt', 'Bleibt Eigentum der Garage Muster AG.', true)],
}
const AGB: SalesContractTermRead = {
  slot: 'general_terms', code: null, text: null, chosenCode: null, chosenUnavailable: false, choices: [],
}

function install(
  contract: SalesContractRead,
  terms: () => SalesContractTermRead[],
  onPatch: (req: FakeRequest) => unknown = () => contract,
) {
  return installFakeBackend([
    { match: /^\/sales\/contracts\/k1$/, method: 'PATCH', handler: onPatch },
    { match: /^\/sales\/contracts\/k1$/, handler: () => contract },
    { match: /^\/sales\/contracts\/k1\/terms$/, handler: () => ({ contractId: 'k1', terms: terms() }) },
    { match: /^\/sales\/contracts\/k1\/documents$/, handler: () => ({ items: [], nextCursor: null }) },
    { match: /^\/sales\/contracts\/k1\/versions$/, handler: () => ({ items: [] }) },
  ])
}

async function openSection() {
  renderWithProviders(
    <Routes>
      <Route path="/sales/contracts/:id" element={<ContractDetailPage />} />
    </Routes>,
    { route: '/sales/contracts/k1' },
  )
  return screen.findByRole('region', { name: i18n.t('contractDetail.terms.title') })
}

afterEach(() => cleanup())

describe('ContractDetailPage — the contract texts (KAN-1329)', () => {
  it('shows what will print, and marks Nexotec’s samples', async () => {
    install(PENDING, () => [WARRANTY, PAYMENT, RETENTION])
    const region = await openSection()

    const warranty = await within(region).findByTestId('contract-term-warranty')
    expect(within(warranty).getByRole('textbox', { name: 'Garantie' })).toHaveProperty('value', 'Ab Platz')
    expect(within(warranty).getByText('Ohne Garantie verkauft.')).toBeTruthy()
    expect(within(warranty).getByText('Vorlage — bitte prüfen')).toBeTruthy()
    const payment = within(region).getByTestId('contract-term-payment')
    expect(within(payment).queryByText('Vorlage — bitte prüfen')).toBeNull()
    const retention = within(region).getByTestId('contract-term-title_retention')
    expect(within(retention).queryByRole('textbox')).toBeNull()
    expect(within(retention).getByText('Bleibt Eigentum der Garage Muster AG.')).toBeTruthy()
  })

  it('says that a place without a line prints nothing, and that a fixed text must not be missing', async () => {
    install({ ...PENDING, contactId: 'c1' } as SalesContractRead, () => [{ ...WARRANTY, code: null, text: null, choices: [] }, PAYMENT, RETENTION, AGB])
    const region = await openSection()

    expect((await within(region).findByTestId('contract-term-warranty')).textContent).toContain(i18n.t('contractDetail.terms.none'))
    expect(within(region).getByTestId('contract-term-general_terms').textContent).toContain(i18n.t('contractDetail.terms.missing'))
    // The page names it among what is still open, as it does every other gap.
    expect(screen.getByTestId('contract-missing').textContent).toContain(i18n.t('contractDetail.missing.terms'))
  })

  it('does not hold the signing back for a warranty place without a line', async () => {
    install(PENDING, () => [{ ...WARRANTY, code: null, text: null, choices: [] }, PAYMENT, RETENTION])
    const region = await openSection()
    await within(region).findByTestId('contract-term-warranty')
    expect(screen.getByTestId('contract-missing').textContent).not.toContain(i18n.t('contractDetail.missing.terms'))
  })

  it('saves the picked line through the contract with its version, and the new wording is read again', async () => {
    const user = userEvent.setup()
    let picked = false
    const patches: FakeRequest[] = []
    install(
      PENDING,
      () => [picked ? { ...WARRANTY, code: 'w.12', chosenCode: 'w.12', text: 'Zwölf Monate.' } : WARRANTY, PAYMENT],
      (req) => {
        patches.push(req)
        picked = true
        return { ...PENDING, version: 5, warrantyTextCode: 'w.12' }
      },
    )
    const region = await openSection()

    await user.click(await within(region).findByRole('textbox', { name: 'Garantie' }))
    await user.click(await screen.findByRole('option', { name: '12 Monate Garantie' }))

    await waitFor(() => expect(patches).toHaveLength(1))
    expect(patches[0].body).toEqual({ warrantyTextCode: 'w.12' })
    expect(patches[0].headers.get('If-Match')).toBe('4')
    expect(await within(region).findByText('Zwölf Monate.')).toBeTruthy()
  })

  it('says that a picked line left the list, and does not invite the signing', async () => {
    install({ ...PENDING, contactId: 'c1' } as SalesContractRead, () => [
      { ...WARRANTY, code: null, text: null, chosenCode: 'w.gone', chosenUnavailable: true },
      PAYMENT,
    ])
    const region = await openSection()

    expect(await within(region).findByText(i18n.t('contractDetail.terms.unavailable'))).toBeTruthy()
    const confirm = screen.getByRole('button', { name: i18n.t('contractDetail.actions.confirm') })
    expect(confirm.getAttribute('data-disabled') ?? confirm.getAttribute('disabled')).not.toBeNull()
  })

  it('reads the texts again when the print is refused for one, and names it as still open', async () => {
    const user = userEvent.setup()
    // The Betrieb switches the general terms off while the page is open.
    let switchedOff = false
    const backend = installFakeBackend([
      { match: /^\/sales\/contracts\/k1$/, handler: () => PENDING },
      {
        match: /^\/sales\/contracts\/k1\/terms$/,
        handler: () => ({ contractId: 'k1', terms: [WARRANTY, PAYMENT, RETENTION, ...(switchedOff ? [AGB] : [])] }),
      },
      {
        method: 'POST',
        match: /^\/sales\/contracts\/k1\/documents$/,
        handler: () => status(409, { error: { code: 'conflict', message: 'english', details: { reason: 'contract_text_missing', slot: 'general_terms' } } }),
      },
      { match: /^\/sales\/contracts\/k1\/documents$/, handler: () => ({ items: [], nextCursor: null }) },
      { match: /^\/sales\/contracts\/k1\/versions$/, handler: () => ({ items: [] }) },
    ])
    const region = await openSection()
    await within(region).findByTestId('contract-term-warranty')
    expect(screen.getByTestId('contract-missing').textContent).not.toContain(i18n.t('contractDetail.missing.terms'))

    switchedOff = true
    const generate = screen.getByRole('button', { name: i18n.t('salesDocuments.generate') })
    await user.click(generate)

    expect(await screen.findByText(i18n.t('apiRefusal.reasons.contract_text_missing'))).toBeTruthy()
    expect((await within(region).findByTestId('contract-term-general_terms')).textContent).toContain(i18n.t('contractDetail.terms.missing'))
    expect(screen.getByTestId('contract-missing').textContent).toContain(i18n.t('contractDetail.missing.terms'))
    await waitFor(() => expect(generate).toHaveProperty('disabled', true))
    expect(backend.callsTo(/\/documents$/, 'POST')).toHaveLength(1)
  })

  it('reads the texts again when the signing is refused for a placeholder without a value', async () => {
    const user = userEvent.setup()
    let changed = false
    installFakeBackend([
      { match: /^\/sales\/contracts\/k1$/, handler: () => ({ ...PENDING, contactId: 'c1', contactLabel: 'Ursula Vogt' }) },
      {
        match: /^\/sales\/contracts\/k1\/terms$/,
        handler: () => ({ contractId: 'k1', terms: [WARRANTY, PAYMENT, changed ? { ...RETENTION, text: null } : RETENTION] }),
      },
      {
        method: 'POST',
        match: /^\/sales\/contracts\/k1\/confirm$/,
        handler: () =>
          status(422, {
            error: {
              code: 'unprocessable_entity',
              message: 'english',
              details: { reason: 'standard_text_placeholder_unresolved', placeholders: [{ token: 'user.full_name', problem: 'unresolved' }] },
            },
          }),
      },
      { match: /^\/sales\/contracts\/k1\/documents$/, handler: () => ({ items: [], nextCursor: null }) },
      { match: /^\/sales\/contracts\/k1\/versions$/, handler: () => ({ items: [] }) },
    ])
    const region = await openSection()
    await within(region).findByTestId('contract-term-title_retention')

    changed = true
    await user.click(screen.getByRole('button', { name: i18n.t('contractDetail.actions.confirm') }))
    const dialog = await screen.findByRole('dialog', { name: i18n.t('contractDetail.confirmDialog.title') })
    await user.click(within(dialog).getByRole('button', { name: i18n.t('contractDetail.confirmDialog.submit') }))

    expect(
      await screen.findByText(i18n.t('apiRefusal.reasons.standard_text_placeholder_unresolved', { placeholders: '{{user.full_name}}' })),
    ).toBeTruthy()
    expect(await within(region).findByText(i18n.t('contractDetail.terms.noValue'))).toBeTruthy()
  })

  it('says a refused pick in the UI language, and reads the list again without the line that left it', async () => {
    const user = userEvent.setup()
    let deleted = false
    install(PENDING, () => [deleted ? { ...WARRANTY, choices: WARRANTY.choices.slice(0, 1) } : WARRANTY], () => {
      deleted = true
      return status(422, { error: { message: 'english', details: { reason: 'contract_text_unknown', slot: 'warranty', code: 'w.12' } } })
    })
    const region = await openSection()
    await user.click(await within(region).findByRole('textbox', { name: 'Garantie' }))
    await user.click(await screen.findByRole('option', { name: '12 Monate Garantie' }))
    expect(await screen.findByText(i18n.t('apiRefusal.reasons.contract_text_unknown'))).toBeTruthy()
    await waitFor(() => expect(screen.queryByRole('option', { name: '12 Monate Garantie', hidden: true })).toBeNull())
  })

  it('a contract cancelled before it was signed shows no texts, never as the words it was signed with', async () => {
    const user = userEvent.setup()
    let contract = { ...PENDING, signedAt: null } as SalesContractRead
    const backend = installFakeBackend([
      {
        method: 'POST',
        match: /^\/sales\/contracts\/k1\/cancel$/,
        handler: () => (contract = { ...contract, status: 'cancelled', version: 5 } as SalesContractRead),
      },
      { match: /^\/sales\/contracts\/k1$/, handler: () => contract },
      { match: /^\/sales\/contracts\/k1\/terms$/, handler: () => ({ contractId: 'k1', terms: [WARRANTY, PAYMENT, RETENTION] }) },
      { match: /^\/sales\/contracts\/k1\/documents$/, handler: () => ({ items: [], nextCursor: null }) },
      { match: /^\/sales\/contracts\/k1\/versions$/, handler: () => ({ items: [] }) },
    ])
    const region = await openSection()
    await within(region).findByTestId('contract-term-warranty')

    const dialog = await openCancelDialog(user)
    await user.type(within(dialog).getByRole('textbox'), 'Kunde verzichtet')
    await user.click(within(dialog).getByRole('button', { name: i18n.t('contractDetail.cancelDialog.submit') }))
    await waitFor(() => expect(backend.callsTo(/\/cancel$/, 'POST')).toHaveLength(1))

    await waitFor(() => expect(screen.queryByRole('region', { name: i18n.t('contractDetail.terms.title') })).toBeNull())
    expect(screen.queryByText(i18n.t('contractDetail.terms.signedHint'))).toBeNull()
  })

  it('shows the signed words read-only, and nothing on a contract signed before the texts', async () => {
    const signed = { ...PENDING, status: 'confirmed', signedAt: '2026-12-25T10:00:00Z' } as SalesContractRead
    install(signed, () => [{ ...RETENTION, choices: [] }, { ...WARRANTY, choices: [] }])
    const region = await openSection()
    expect(await within(region).findByText('Ohne Garantie verkauft.')).toBeTruthy()
    expect(within(region).getByText(i18n.t('contractDetail.terms.signedHint'))).toBeTruthy()
    expect(within(region).queryByRole('textbox')).toBeNull()
    cleanup()

    install(signed, () => [])
    renderWithProviders(
      <Routes>
        <Route path="/sales/contracts/:id" element={<ContractDetailPage />} />
      </Routes>,
      { route: '/sales/contracts/k1' },
    )
    expect(await screen.findByTestId('contract-signed-at')).toBeTruthy()
    await waitFor(() => expect(screen.queryByRole('region', { name: i18n.t('contractDetail.terms.title') })).toBeNull())
  })
})
