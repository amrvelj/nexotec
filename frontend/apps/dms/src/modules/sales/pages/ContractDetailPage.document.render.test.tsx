// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { cleanup, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend, status } from '../../../test/fakeBackend'
import type { SalesContractRead } from '../../../api/types'
import { confirmInDialog } from '../test/confirmContract'
import { ContractDetailPage } from './ContractDetailPage'

// KAN-955 (Anto, 11.12.2026): «Vertrag bestätigen» writes the contract's document when it has none,
// so the page shows it at once; and (Anto, 15.12.2026) a car it would take into stock without brand
// or model is refused in the user's language, naming which car and where to complete it.

const CONTRACT = {
  id: 'k1', contractNumber: 'C-000002', offerNumber: null, status: 'pending', version: 3,
  contactId: 'cust-1', contactLabel: 'Ursula Vogt', vehicleSource: 'manual', vehicleLabel: 'Audi A4',
  grossPrice: '32000.00', tradeInValue: null, payable: null, margin: null, financing: null, signedAt: null,
} as unknown as SalesContractRead

const DOCUMENT = {
  id: 'd1', ownerType: 'contract', ownerId: 'k1', version: 1, correspondenceLanguage: 'de',
  renderedAt: '2026-12-25T10:00:00Z', renderedBy: 'u-1', lastDelivery: null,
}

function install(confirm: () => unknown) {
  let signed = false
  return installFakeBackend([
    { method: 'GET', match: /^\/sales\/contracts\/k1$/, handler: () => CONTRACT },
    { method: 'GET', match: /^\/sales\/contracts\/k1\/documents$/, handler: () => ({ items: signed ? [DOCUMENT] : [], nextCursor: null }) },
    { method: 'GET', match: /^\/sales\/documents\/d1\/pdf$/, handler: () => ({}) },
    { method: 'GET', match: /^\/sales\/contracts\/k1\/versions$/, handler: () => ({ items: [] }) },
    {
      method: 'GET',
      match: /^\/sales\/contracts\/k1\/handover$/,
      handler: () => ({ contractId: 'k1', deliveryDate: null, deliveryTime: null, deliveryTentative: false, version: 0, updatedAt: null }),
    },
    {
      method: 'POST',
      match: /^\/sales\/contracts\/k1\/confirm$/,
      handler: () => {
        signed = true
        return confirm()
      },
    },
  ])
}

async function confirmContract() {
  const user = userEvent.setup()
  renderWithProviders(
    <Routes>
      <Route path="/sales/contracts/:id" element={<ContractDetailPage />} />
    </Routes>,
    { route: '/sales/contracts/k1' },
  )
  await user.click(await screen.findByRole('button', { name: i18n.t('contractDetail.actions.confirm') }))
  await confirmInDialog(user)
}

const refusedWith = (details: Record<string, unknown>) => () =>
  status(422, { error: { code: 'unprocessable_entity', message: 'The API says it in English.', details } })

afterEach(async () => {
  cleanup()
  await i18n.changeLanguage('de')
})

describe('ContractDetailPage: the document written at the signing (KAN-955)', () => {
  it('shows the document the confirmation wrote, without a reload', async () => {
    const backend = install(() => ({ ...CONTRACT, status: 'confirmed', version: 4, signedAt: '2026-12-25T10:00:00Z' }))
    await confirmContract()

    await waitFor(() => expect(backend.callsTo(/\/k1\/documents$/, 'GET').length).toBeGreaterThan(1))
    expect((await screen.findAllByText(i18n.t('salesDocuments.version', { version: 1 }))).length).toBeGreaterThan(0)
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
