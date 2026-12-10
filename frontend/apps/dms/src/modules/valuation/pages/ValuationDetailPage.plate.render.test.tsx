// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { screen } from '@testing-library/react'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend } from '../../../test/fakeBackend'
import type { ValuationRead } from '../../../api/types'
import { ValuationDetailPage } from './ValuationDetailPage'

// KAN-948 (E2E 2026-12-03): the valuation's plate read «ZH348117», as typed, not the
// register's spelling «ZH 348117».

const VALUATION = {
  id: 'val-1', valuationNumber: 'B-000001', status: 'valid', source: 'manual', hasSignedContract: false,
  contactId: null, vehicleId: null, vehicleMake: 'Volkswagen', vehicleModel: 'Golf', vehicleTrim: null, vehicleVin: null,
  vehiclePlate: 'ZH348117', finalOffer: '18000.00', deductions: [], version: 1, validFrom: '2026-10-01T08:00:00Z',
  validUntil: '2026-10-31T08:00:00Z', vehicleFirstRegistration: null, createdAt: '2026-10-01T08:00:00Z',
  updatedAt: '2026-10-01T08:00:00Z',
} as unknown as ValuationRead

describe('ValuationDetailPage — the plate in the register’s spelling (KAN-948)', () => {
  it('shows a plate typed «ZH348117» as «ZH 348117»', async () => {
    installFakeBackend([{ method: 'GET', match: /^\/valuations\/val-1$/, handler: () => VALUATION }])
    renderWithProviders(
      <Routes>
        <Route path="/valuations/:id" element={<ValuationDetailPage />} />
      </Routes>,
      { route: '/valuations/val-1' },
    )

    await screen.findByText('B-000001')
    expect(screen.getByText('ZH 348117')).toBeInTheDocument()
    expect(screen.queryByText('ZH348117')).not.toBeInTheDocument()
  })
})
