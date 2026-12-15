// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { screen } from '@testing-library/react'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend } from '../../../test/fakeBackend'
import type { ValuationRead } from '../../../api/types'
import { ValuationDetailPage } from './ValuationDetailPage'

// KAN-872 PR-3 (ADR-370): a role reading Bewertungen «ohne Preise» gets every valuation figure as
// null. The value card reads «—» for the final offer and each deduction, never CHF 0.

const VALUATION = {
  id: 'val-1', valuationNumber: 'B-000001', status: 'valid', source: 'manual', hasSignedContract: false,
  contactId: null, vehicleId: null, vehicleMake: 'Porsche', vehicleModel: '911', vehicleTrim: null, vehicleVin: null,
  providerValue: null, finalOffer: null, deductions: [{ label: 'Hagelschaden', amount: null }], version: 1,
  validFrom: '2026-10-01T08:00:00Z', validUntil: '2026-10-31T08:00:00Z', vehicleFirstRegistration: null,
  createdAt: '2026-10-01T08:00:00Z', updatedAt: '2026-10-01T08:00:00Z',
} as unknown as ValuationRead

describe('ValuationDetailPage — the figures withheld (KAN-872 PR-3)', () => {
  it('reads «—» for the final offer and the deduction, never CHF 0', async () => {
    installFakeBackend([{ method: 'GET', match: /^\/valuations\/val-1$/, handler: () => VALUATION }])
    renderWithProviders(
      <Routes>
        <Route path="/valuations/:id" element={<ValuationDetailPage />} />
      </Routes>,
      { route: '/valuations/val-1' },
    )

    await screen.findByText('B-000001')
    const finalOffer = screen.getByText(i18n.t('valuationDetail.valueCard.finalOffer')).nextElementSibling
    expect(finalOffer?.textContent).toBe('—')
    expect(screen.getByText('Hagelschaden')).toBeInTheDocument()
    expect(screen.getByText('− —')).toBeInTheDocument()
    expect(document.body.textContent).not.toMatch(/CHF\s*0[.,]00/)
  })
})
