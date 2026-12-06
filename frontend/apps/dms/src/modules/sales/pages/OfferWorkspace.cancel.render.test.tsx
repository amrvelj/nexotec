// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { Route, Routes, useLocation } from 'react-router-dom'
import { cleanup, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend } from '../../../test/fakeBackend'
import type { SalesOfferRead } from '../../../api/types'
import { OfferWorkspacePage } from './OfferWorkspacePage'

// KAN-944 — the draft workspace's overflow is the offer's row menu (ADR-061): «Offerte
// stornieren» asks for the reason and cancels the draft, which then leaves the workspace for the
// offer's page; «Vertrag erstellen» is there, disabled with the draft's reason.

const DRAFT = {
  id: 'o1', offerNumber: 'ANG-2026-0001', status: 'draft', contactId: null, contactLabel: null,
  vehicleSource: null, stockItemId: null, vehicleLabel: null, tradeInVehicleId: null, tradeInConfigurationId: null,
  tradeInLabel: null, tradeInVin: null, tradeInValuationId: null, tradeInValue: null, containers: [], version: 4,
  leasingDownPayment: null, leasingTermMonths: null, leasingKmPerYear: null,
  liveContractId: null, liveContractNumber: null, ownerUserId: null, ownerLabel: null,
} as unknown as SalesOfferRead

function OfferStub() {
  return <div data-testid="offer-page">{useLocation().pathname}</div>
}

afterEach(() => cleanup())

describe('OfferWorkspace — «Offerte stornieren» in the draft’s overflow (KAN-944)', () => {
  it('cancels the draft with its reason and leaves for the offer’s page', async () => {
    const user = userEvent.setup()
    const backend = installFakeBackend([
      { method: 'GET', match: /^\/sales\/offers\/o1$/, handler: () => DRAFT },
      { method: 'GET', match: /^\/sales\/offers\/o1\/line-items$/, handler: () => ({ items: [] }) },
      { method: 'GET', match: /^\/integrations\/capabilities\//, handler: () => ({ capabilityCode: 'x', granted: false }) },
      { method: 'POST', match: /^\/sales\/offers\/o1\/cancel$/, handler: () => ({ ...DRAFT, status: 'cancelled', version: 5 }) },
    ])
    renderWithProviders(
      <Routes>
        <Route path="/sales/offers/:id/edit" element={<OfferWorkspacePage />} />
        <Route path="/sales/offers/:id" element={<OfferStub />} />
      </Routes>,
      { route: '/sales/offers/o1/edit' },
    )

    await user.click(await screen.findByRole('button', { name: i18n.t('common.moreActions') }))
    const createContract = await screen.findByRole('menuitem', { name: new RegExp(i18n.t('offerDetail.actions.createContract')) })
    expect(createContract).toBeDisabled()
    expect(createContract).toHaveTextContent(i18n.t('offerDetail.createContractDisabled.draft'))
    await user.click(screen.getByRole('menuitem', { name: new RegExp(i18n.t('offerDetail.actions.cancel')) }))

    const dialog = await screen.findByRole('dialog')
    await user.type(within(dialog).getByRole('textbox'), 'Kunde kauft nicht')
    await user.click(within(dialog).getByRole('button', { name: i18n.t('offerDetail.actions.cancel') }))

    await waitFor(() => expect(backend.callsTo(/^\/sales\/offers\/o1\/cancel$/, 'POST')).toHaveLength(1))
    const [call] = backend.callsTo(/^\/sales\/offers\/o1\/cancel$/, 'POST')
    expect(call.body).toEqual({ reason: 'Kunde kauft nicht' })
    expect(call.headers.get('If-Match')).toBe('4')
    expect(await screen.findByTestId('offer-page')).toHaveTextContent('/sales/offers/o1')
  })
})
