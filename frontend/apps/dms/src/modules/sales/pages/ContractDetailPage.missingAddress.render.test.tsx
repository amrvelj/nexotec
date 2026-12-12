// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend } from '../../../test/fakeBackend'
import { contact } from '../../../test/fixtures'
import type { ContactRead, SalesContractRead } from '../../../api/types'
import { ContractDetailPage } from './ContractDetailPage'

// KAN-924 — D-20: a buyer without a usable domicile address is refused at
// «Vertrag bestätigen» (409 missing_address), but the page said so only after
// the click. The action is now disabled before it, with that reason (ADR-061),
// as it already was for a do-not-contact buyer.

const CONTRACT = {
  id: 'k1', contractNumber: 'C-000001', offerNumber: 'O-000001', status: 'pending', version: 3,
  contactId: 'cust-1', contactLabel: 'Ursula Vogt', vehicleSource: 'stock', vehicleLabel: 'Seat Leon',
  grossPrice: '32000.00', tradeInValue: null, payable: null, margin: null, financing: null,
} as unknown as SalesContractRead

const ADDRESS = {
  id: 'a1', addressType: 'domicile', addressStreet: 'Bahnhofstrasse', addressLine2: null, addressHouseNumber: '1',
  addressPostalCode: '8001', addressLocality: 'Zürich', addressCountry: 'CH', isPrimary: true,
} as unknown as NonNullable<ContactRead['address']>

function renderWithBuyer(buyer: ContactRead) {
  const backend = installFakeBackend([
    { match: /^\/sales\/contracts\/k1$/, handler: () => CONTRACT },
    { match: /^\/sales\/contracts\/k1\/documents$/, handler: () => ({ items: [], nextCursor: null }) },
    { match: /^\/sales\/contracts\/k1\/versions$/, handler: () => ({ items: [] }) },
    { match: /^\/contacts\/cust-1$/, handler: () => buyer },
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
  await i18n.changeLanguage('de')
})

describe('ContractDetailPage — a buyer without an address cannot be confirmed, said before the click (KAN-924)', () => {
  for (const lng of ['de', 'fr', 'it', 'en'] as const) {
    it(`disables «${lng === 'de' ? 'Vertrag bestätigen' : 'confirm'}» and says why (${lng})`, async () => {
      await i18n.changeLanguage(lng)
      const user = userEvent.setup()
      const backend = renderWithBuyer(contact({ id: 'cust-1', address: null }))

      const confirmButton = () => screen.getByRole('button', { name: i18n.t('contractDetail.actions.confirm') })
      await waitFor(() => expect(confirmButton()).toBeDisabled())
      await user.hover(confirmButton().parentElement as HTMLElement)
      expect(await screen.findByText(i18n.t('apiRefusal.reasons.missing_address'))).toBeInTheDocument()
      expect(backend.callsTo(/^\/sales\/contracts\/k1\/confirm$/, 'POST')).toHaveLength(0)
    })
  }

  it('a buyer with a usable address leaves «Vertrag bestätigen» enabled', async () => {
    renderWithBuyer(contact({ id: 'cust-1', address: ADDRESS }))
    const confirm = await screen.findByRole('button', { name: i18n.t('contractDetail.actions.confirm') })
    // Give the buyer's record time to arrive; the action stays enabled.
    await new Promise((resolve) => setTimeout(resolve, 50))
    expect(confirm).toBeEnabled()
  })
})

