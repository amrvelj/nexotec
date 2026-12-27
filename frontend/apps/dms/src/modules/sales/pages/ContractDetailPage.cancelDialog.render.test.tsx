// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { openCancelDialog } from '../test/cancelContract'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend, status } from '../../../test/fakeBackend'
import type { SalesContractRead } from '../../../api/types'
import { ContractDetailPage } from './ContractDetailPage'

// KAN-1330 (PRD Sales FR-S-11: «Cancel Contract (confirm dialog)»): «Stornieren …» asks in a
// dialog of the app, never in the browser's box. It says only what cancelling THIS contract
// undoes — the car's reservation, the trade-in valuation, the trade-in's car in stock — and takes the reason.

const t = (key: string, options?: Record<string, unknown>) => i18n.t(key, options)

const PENDING = {
  id: 'k1', contractNumber: 'C-000001', offerNumber: 'O-000001', status: 'pending', version: 3,
  contactId: null, contactLabel: null, vehicleSource: 'stock', vehicleLabel: 'Seat Leon',
  grossPrice: '32000.00', tradeInValue: null, payable: null, margin: null, financing: null,
  reservationId: null, tradeInValuationId: null, signedAt: null,
} as unknown as SalesContractRead
const SIGNED = { ...PENDING, status: 'confirmed', signedAt: '2026-12-22T09:00:00Z', reservationId: 'r1' } as SalesContractRead

function renderContract(contract: SalesContractRead, answers: Array<() => unknown> = []) {
  const backend = installFakeBackend([
    { method: 'GET', match: /^\/sales\/contracts\/k1$/, handler: () => contract },
    { match: /^\/sales\/contracts\/k1\/documents$/, handler: () => ({ items: [] }) },
    { match: /^\/sales\/contracts\/k1\/versions$/, handler: () => ({ items: [] }) },
    { method: 'GET', match: /^\/sales\/contracts\/k1\/terms$/, handler: () => ({ terms: [] }) },
    {
      method: 'POST', match: /^\/sales\/contracts\/k1\/cancel$/,
      handler: () => (answers.shift() ?? (() => ({ ...contract, status: 'cancelled', version: contract.version + 1 })))(),
    },
  ])
  renderWithProviders(
    <Routes>
      <Route path="/sales/contracts/:id" element={<ContractDetailPage />} />
    </Routes>,
    { route: '/sales/contracts/k1' },
  )
  return backend
}

afterEach(async () => {
  vi.restoreAllMocks()
  await i18n.changeLanguage('de')
})

describe('ContractDetailPage — «Stornieren …» asks in a dialog (KAN-1330)', () => {
  for (const lng of ['de', 'fr', 'it', 'en'] as const) {
    it(`names the contract, takes a reason and sends it, never through the browser's box (${lng})`, async () => {
      await i18n.changeLanguage(lng)
      const user = userEvent.setup()
      const prompt = vi.spyOn(window, 'prompt').mockReturnValue('Browser')
      const backend = renderContract(PENDING)

      const dialog = await openCancelDialog(user)
      expect(prompt).not.toHaveBeenCalled()
      expect(dialog).toHaveTextContent('C-000001')
      expect(within(dialog).getByText(t('contractDetail.cancelDialog.whatPending'))).toBeInTheDocument()
      if (lng === 'de') {
        expect(within(dialog).getByRole('button', { name: 'Abbrechen' })).toBeInTheDocument()
        expect(within(dialog).getByRole('button', { name: 'Vertrag stornieren' })).toBeInTheDocument()
      }

      await user.type(within(dialog).getByRole('textbox'), '  Kunde verzichtet  ')
      await user.click(within(dialog).getByRole('button', { name: t('contractDetail.cancelDialog.submit') }))
      await waitFor(() => expect(backend.callsTo(/\/cancel$/, 'POST')).toHaveLength(1))
      expect(backend.callsTo(/\/cancel$/, 'POST')[0].body).toEqual({ reason: 'Kunde verzichtet' })
      await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    })
  }

  it('a pending contract that holds nothing promises nothing: no car, no valuation', async () => {
    renderContract(PENDING)
    const dialog = await openCancelDialog(userEvent.setup())
    expect(within(dialog).queryByText(t('contractDetail.cancelDialog.whatReservation'))).toBeNull()
    expect(within(dialog).queryByText(t('contractDetail.cancelDialog.whatValuationFreed'))).toBeNull()
    expect(within(dialog).queryByText(t('contractDetail.cancelDialog.whatValuationUsed'))).toBeNull()
  })

  it('a pending contract with a reservation and a trade-in valuation frees both', async () => {
    renderContract({ ...PENDING, reservationId: 'r1', tradeInValuationId: 'val-1' } as SalesContractRead)
    const dialog = await openCancelDialog(userEvent.setup())
    expect(within(dialog).getByText(t('contractDetail.cancelDialog.whatReservation'))).toBeInTheDocument()
    expect(within(dialog).getByText(t('contractDetail.cancelDialog.whatValuationFreed'))).toBeInTheDocument()
  })

  it('a signed contract frees its car, keeps its valuation used and does not open again', async () => {
    renderContract({ ...SIGNED, tradeInValuationId: 'val-1' } as SalesContractRead)
    const dialog = await openCancelDialog(userEvent.setup())
    expect(within(dialog).getByText(t('contractDetail.cancelDialog.whatSigned'))).toBeInTheDocument()
    expect(within(dialog).queryByText(t('contractDetail.cancelDialog.whatPending'))).toBeNull()
    expect(within(dialog).getByText(t('contractDetail.cancelDialog.whatReservation'))).toBeInTheDocument()
    expect(within(dialog).getByText(t('contractDetail.cancelDialog.whatValuationUsed'))).toBeInTheDocument()
    expect(within(dialog).queryByText(t('contractDetail.cancelDialog.whatValuationFreed'))).toBeNull()
  })

  it('a signed contract on a configured car frees it too: Stock holds that reservation itself (KAN-158)', async () => {
    renderContract({ ...SIGNED, vehicleSource: 'manual', reservationId: null } as SalesContractRead)
    const dialog = await openCancelDialog(userEvent.setup())
    expect(within(dialog).getByText(t('contractDetail.cancelDialog.whatReservation'))).toBeInTheDocument()
  })

  // KAN-1694 (PRD Stock FR-I-02b): Stock deletes the car of a signed contract's trade-in, unless something holds it.
  it.each([
    ['its vehicle', { tradeInVehicleId: 'v-1' }],
    ['its configuration', { tradeInConfigurationId: 'cfg-1' }],
    ['its VIN', { tradeInVin: 'WVWZZZ1KZAW001694' }],
  ])('a signed contract with a trade-in, known by %s, says what becomes of that car', async (_, tradeIn) => {
    renderContract({ ...SIGNED, ...tradeIn } as SalesContractRead)
    const dialog = await openCancelDialog(userEvent.setup())
    expect(within(dialog).getByText(t('contractDetail.cancelDialog.whatTradeInItem'))).toBeInTheDocument()
  })

  it.each([
    ['de', 'bleibt es im Lager', 'inseriert'],
    ['en', 'it stays in stock', 'listed'],
    ['fr', 'il reste en stock', 'en ligne'],
    ['it', 'resta in stock', 'pubblicato'],
  ])('never promises that a listed car goes (%s)', async (lng, stays, listed) => {
    await i18n.changeLanguage(lng)
    renderContract({ ...SIGNED, tradeInVehicleId: 'v-1' } as SalesContractRead)
    const sentence = within(await openCancelDialog(userEvent.setup())).getByText(t('contractDetail.cancelDialog.whatTradeInItem'))
    expect(sentence).toHaveTextContent(stays)
    expect(sentence).toHaveTextContent(listed)
  })

  it.each([
    ['a pending contract: its trade-in is not in stock yet', { ...PENDING, tradeInVehicleId: 'v-1' }],
    ['a signed contract without a trade-in', SIGNED],
    // Sales publishes no trade-in without a car, so Stock never took one in (`has_trade_in`).
    ['a signed contract with a valuation but no car', { ...SIGNED, tradeInValuationId: 'val-1' }],
  ])('says nothing of a trade-in car for %s', async (_, contract) => {
    renderContract(contract as SalesContractRead)
    const dialog = await openCancelDialog(userEvent.setup())
    expect(within(dialog).queryByText(t('contractDetail.cancelDialog.whatTradeInItem'))).toBeNull()
  })

  it('without a reason nothing is sent and the field says so; the field takes no more than the server does', async () => {
    const user = userEvent.setup()
    const backend = renderContract(PENDING)
    const dialog = await openCancelDialog(user)
    expect(within(dialog).getByRole('textbox')).toHaveAttribute('maxlength', '500')
    await user.type(within(dialog).getByRole('textbox'), '   ')
    await user.click(within(dialog).getByRole('button', { name: t('contractDetail.cancelDialog.submit') }))
    expect(await within(dialog).findByText(t('contractDetail.cancelDialog.reasonRequired'))).toBeInTheDocument()
    expect(backend.callsTo(/\/cancel$/, 'POST')).toHaveLength(0)
  })

  it('«Abbrechen» sends nothing and drops the reason typed', async () => {
    const user = userEvent.setup()
    const backend = renderContract(PENDING)
    const dialog = await openCancelDialog(user)
    await user.type(within(dialog).getByRole('textbox'), 'Versehen')
    await user.click(within(dialog).getByRole('button', { name: t('common.cancel') }))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    expect(backend.callsTo(/\/cancel$/, 'POST')).toHaveLength(0)
    expect(within(await openCancelDialog(user)).getByRole('textbox')).toHaveValue('')
  })

  it('KAN-1719: a cancellation nobody answered may be done: the page does not say it is not, and reads the contract again', async () => {
    const user = userEvent.setup()
    const backend = renderContract(PENDING, [() => Promise.reject(new TypeError('Failed to fetch'))])
    const dialog = await openCancelDialog(user)
    await user.type(within(dialog).getByRole('textbox'), 'Kunde verzichtet')
    await user.click(within(dialog).getByRole('button', { name: t('contractDetail.cancelDialog.submit') }))
    expect(await screen.findByText(t('common.noAnswer.write'))).toBeInTheDocument()
    expect(screen.queryByText(t('contractDetail.errors.cancelRefused.title'))).not.toBeInTheDocument()
    await waitFor(() => expect(backend.callsTo(/^\/sales\/contracts\/k1$/, 'GET').length).toBeGreaterThan(1))
  })

  it('a contract changed meanwhile is read again, the page says so and the reason is still there', async () => {
    const user = userEvent.setup()
    const backend = renderContract(PENDING, [
      () => status(409, { error: { code: 'conflict', message: 'Stale', details: { currentVersion: 4 } } }),
    ])
    const dialog = await openCancelDialog(user)
    await user.type(within(dialog).getByRole('textbox'), 'Kunde verzichtet')
    await user.click(within(dialog).getByRole('button', { name: t('contractDetail.cancelDialog.submit') }))
    expect(await screen.findByText(t('contractDetail.errors.cancelRefused.staleVersion'))).toBeInTheDocument()
    await waitFor(() => expect(backend.callsTo(/^\/sales\/contracts\/k1$/, 'GET').length).toBeGreaterThan(1))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    expect(within(await openCancelDialog(user)).getByRole('textbox')).toHaveValue('Kunde verzichtet')
  })
})
