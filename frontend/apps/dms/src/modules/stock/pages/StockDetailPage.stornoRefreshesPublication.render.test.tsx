// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { cleanup, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { ALL_ENTITLEMENTS, installFakeBackend } from '../../../test/fakeBackend'
import type { StockItemRead } from '../../../api/types'
import { StockDetailPage } from './StockDetailPage'

// KAN-766 (review): the storno takes the car off every marketplace and the
// website, so the Publikation tab's reads are fetched anew — never a card that
// still says «auf der Website» right after the pop-up said it was removed.

const ID = 'st-1'
const ITEM = {
  id: ID, stockNumber: 'S-000766', vehicleLabel: 'VW Golf GTI', vin: 'WVWZZZ1KZAW766001', vehicleId: null,
  configurationId: null, condition: 'used', lifecycleStatus: 'in_stock', reservationState: 'none', leftStockAt: null,
  conditionChangeTargets: [], purchasePrice: '21111.00', purchaseDate: '2026-02-01', supplierLabel: 'Garage Lieferant AG',
  inStockAt: '2026-03-02T10:00:00Z', version: 3, createdAt: '2026-03-01T00:00:00Z', updatedAt: '2026-03-01T00:00:00Z',
} as unknown as StockItemRead

afterEach(() => cleanup())

describe('StockDetailPage — «Einkauf stornieren» refreshes the publication reads (KAN-766)', () => {
  it('invalidates the website listing and every channel read once the storno answered', async () => {
    const page = { items: [], nextCursor: null, total: 0, totalIsEstimate: false }
    installFakeBackend([
      {
        method: 'GET',
        match: /\/auth\/me$/,
        handler: () => ({
          user: { id: 'u-1', firstName: 'Mia', lastName: 'Muster', email: 'mia@example.ch', accessRoles: ['sales'], isDealerManager: false },
          activeDealership: { id: 'dealership-1', legalName: 'Test Motors AG' },
          memberships: [{ id: 'dealership-1', legalName: 'Test Motors AG' }],
          entitlements: ALL_ENTITLEMENTS,
          writableCapabilities: ['stock_items', 'stock_acquisition'],
        }),
      },
      { method: 'GET', match: /\/reference-data/, handler: () => ({ lists: [] }) },
      { method: 'GET', match: new RegExp(`^/inventory/stock-items/${ID}$`), handler: () => ITEM },
      { method: 'GET', match: new RegExp(`^/inventory/stock-items/${ID}/ledger-entries$`), handler: () => ({ items: [] }) },
      { method: 'GET', match: /^\/sales\/(offers|contracts)$/, handler: () => page },
      {
        method: 'POST',
        match: new RegExp(`^/inventory/stock-items/${ID}/purchase/storno$`),
        handler: () => ({ ...ITEM, lifecycleStatus: 'pipeline', purchasePrice: null, version: 4, withdrawnFrom: ['website'], stillShownOn: [] }),
      },
    ])
    const user = userEvent.setup()
    const { queryClient } = renderWithProviders(
      <Routes>
        <Route path="/stock/:id" element={<StockDetailPage />} />
      </Routes>,
      { route: `/stock/${ID}` },
    )
    const invalidated = vi.spyOn(queryClient, 'invalidateQueries')

    await screen.findAllByText('VW Golf GTI')
    await user.click(screen.getByText(i18n.t('stockDetail.purchase.title')))
    await user.click(screen.getByRole('button', { name: i18n.t('stockDetail.purchase.storno.button') }))
    await user.type(
      screen.getByRole('textbox', { name: (n) => n.startsWith(i18n.t('stockDetail.purchase.storno.reasonLabel')) }),
      'Falsch gebucht',
    )
    await user.click(within(screen.getByRole('dialog')).getByRole('button', { name: i18n.t('stockDetail.purchase.storno.submit') }))

    await screen.findByRole('dialog', { name: i18n.t('stockDetail.purchase.storno.withdrawnTitle') })
    const keys = () => invalidated.mock.calls.map(([filters]) => JSON.stringify(filters?.queryKey))
    await waitFor(() => expect(keys()).toContain(JSON.stringify(['stock-item', ID, 'website-listing'])))
    // A prefix: every channel's read (['stock-item', id, 'publishing', channel]).
    expect(keys()).toContain(JSON.stringify(['stock-item', ID, 'publishing']))
  })
})
