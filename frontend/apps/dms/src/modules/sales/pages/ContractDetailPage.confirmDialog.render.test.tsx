// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend } from '../../../test/fakeBackend'
import type { SalesContractRead } from '../../../api/types'
import { ContractDetailPage } from './ContractDetailPage'

// KAN-1563 (Anto, 24.12.2026, A): «Vertrag bestätigen» asks once and says what it does; the
// contract is signed today (shown, not editable); the agreed delivery day is optional and is
// sent with the confirmation. A signed contract shows «Unterzeichnet am».

const CONTRACT = {
  id: 'k1',
  contractNumber: 'C-000001',
  offerNumber: 'O-000001',
  status: 'pending',
  version: 3,
  contactId: 'cust-1',
  contactLabel: 'Ursula Vogt',
  vehicleSource: 'stock',
  vehicleLabel: 'Seat Leon',
  grossPrice: '32000.00',
  tradeInValue: null,
  payable: null,
  margin: null,
  financing: null,
  signedAt: null,
} as unknown as SalesContractRead

function install(contract: SalesContractRead = CONTRACT) {
  return installFakeBackend([
    { method: 'GET', match: /^\/sales\/contracts\/k1$/, handler: () => contract },
    { match: /^\/sales\/contracts\/k1\/documents$/, handler: () => ({ items: [], nextCursor: null }) },
    { match: /^\/sales\/contracts\/k1\/versions$/, handler: () => ({ items: [] }) },
    {
      match: /^\/sales\/contracts\/k1\/handover$/,
      handler: () => ({ contractId: 'k1', deliveryDate: '2027-02-01', deliveryTime: null, deliveryTentative: false, version: 1, updatedAt: null }),
    },
    {
      method: 'POST',
      match: /^\/sales\/contracts\/k1\/confirm$/,
      handler: () => ({ ...CONTRACT, status: 'confirmed', version: 4, signedAt: '2026-12-25T10:00:00Z' }),
    },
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

function todayCh(): string {
  const now = new Date()
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${pad(now.getDate())}.${pad(now.getMonth() + 1)}.${now.getFullYear()}`
}

afterEach(async () => {
  await i18n.changeLanguage('de')
})

describe('ContractDetailPage — «Vertrag bestätigen» asks once (KAN-1563)', () => {
  it('the click opens the dialog and sends nothing; cancelling sends nothing either', async () => {
    const user = userEvent.setup()
    const backend = install()
    renderPage()

    await user.click(await screen.findByRole('button', { name: i18n.t('contractDetail.actions.confirm') }))

    const dialog = await screen.findByRole('dialog', { name: i18n.t('contractDetail.confirmDialog.title') })
    expect(within(dialog).getByText(i18n.t('contractDetail.confirmDialog.what'))).toBeInTheDocument()
    expect(within(dialog).getByTestId('confirm-signed-on')).toHaveTextContent(
      i18n.t('contractDetail.confirmDialog.signedOn', { date: todayCh() }),
    )
    // The signing day is shown, never asked: the only field is the delivery day.
    const inputs = dialog.querySelectorAll('input')
    expect(inputs).toHaveLength(1)
    expect(inputs[0]).toBe(within(dialog).getByLabelText(i18n.t('contractDetail.confirmDialog.deliveryDate')))
    await user.click(within(dialog).getByRole('button', { name: i18n.t('common.cancel') }))
    expect(backend.callsTo(/\/confirm$/, 'POST')).toHaveLength(0)
  })

  it('a delivery day entered in the dialog is sent with the confirmation', async () => {
    const user = userEvent.setup()
    const backend = install()
    renderPage()

    await user.click(await screen.findByRole('button', { name: i18n.t('contractDetail.actions.confirm') }))
    const dialog = await screen.findByRole('dialog', { name: i18n.t('contractDetail.confirmDialog.title') })
    fireEvent.change(within(dialog).getByLabelText(i18n.t('contractDetail.confirmDialog.deliveryDate')), {
      target: { value: '2027-02-01' },
    })
    await user.click(within(dialog).getByRole('button', { name: i18n.t('contractDetail.confirmDialog.submit') }))

    await waitFor(() => expect(backend.callsTo(/\/confirm$/, 'POST')).toHaveLength(1))
    const [call] = backend.callsTo(/\/confirm$/, 'POST')
    expect(call.body).toEqual({ deliveryDate: '2027-02-01' })
    expect(call.headers.get('If-Match')).toBe('3')
    expect(await screen.findByTestId('contract-signed-at')).toHaveTextContent(
      i18n.t('contractDetail.signedAt', { date: '25.12.2026' }),
    )
  })

  it('without a delivery day the confirmation is sent without a body', async () => {
    const user = userEvent.setup()
    const backend = install()
    renderPage()

    await user.click(await screen.findByRole('button', { name: i18n.t('contractDetail.actions.confirm') }))
    const dialog = await screen.findByRole('dialog', { name: i18n.t('contractDetail.confirmDialog.title') })
    await user.click(within(dialog).getByRole('button', { name: i18n.t('contractDetail.confirmDialog.submit') }))

    await waitFor(() => expect(backend.callsTo(/\/confirm$/, 'POST')).toHaveLength(1))
    expect(backend.callsTo(/\/confirm$/, 'POST')[0].body ?? null).toBeNull()
  })

  it.each(['fr', 'it', 'en'] as const)('the dialog is translated (%s)', async (language) => {
    await i18n.changeLanguage(language)
    const user = userEvent.setup()
    install()
    renderPage()

    await user.click(await screen.findByRole('button', { name: i18n.t('contractDetail.actions.confirm') }))
    const dialog = await screen.findByRole('dialog', { name: i18n.t('contractDetail.confirmDialog.title') })
    expect(i18n.t('contractDetail.confirmDialog.title')).not.toBe(i18n.getFixedT('de')('contractDetail.confirmDialog.title'))
    expect(within(dialog).getByLabelText(i18n.t('contractDetail.confirmDialog.deliveryDate'))).toBeInTheDocument()
  })
})
