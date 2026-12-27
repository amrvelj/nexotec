// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, within } from '@testing-library/react'
import { MantineProvider } from '@mantine/core'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { AuthProvider } from '../../../../auth/AuthContext'
import { testTheme } from '../../../../test/testTheme'
import i18n from '../../../../i18n'
import { installFakeBackend } from '../../../../test/fakeBackend'
import { TranslatedOverlayProvider } from '../../../../test/TranslatedOverlayProvider'
import { MemoryRouter } from 'react-router-dom'
import { DetailsTab } from './DetailsTab'
import type { StockItemRead } from '../../../../api/types'

// KAN-872: the tab asks the session whether the trade-in's valuation may be read.
beforeEach(() => {
  installFakeBackend([])
})


afterEach(async () => {
  await i18n.changeLanguage('de')
})

const NOW = '2026-10-01T09:00:00Z'
const ITEM: StockItemRead = {
  id: 's1', stockNumber: 'ST-1001', vehicleLabel: 'VW Golf GTI', vin: 'WVWZZZ1KZ00000001', vehicleId: null,
  condition: 'used', conditionChangeTargets: [], lifecycleStatus: 'in_stock', reservationState: 'none', ageingBucket: 'green',
  odometerKm: 12500, listPrice: '42500.00', effectivePrice: '41900.50', basePrice: null, bodyStyle: null,
  exteriorColour: null, firstRegistrationDate: '2021-04-01', inStockAt: NOW, leftStockAt: null, notForListingAt: null, notForListingBy: null, notForListingByLabel: null, isInvoiceable: true,
  locationId: null, locationLabel: null, notionalInputTaxAmount: null, notionalInputTaxApplicable: null,
  notionalInputTaxOverridden: false, notionalInputTaxRate: null, orderDate: null, expectedDelivery: null,
  pipelineRef: null, purchaseDate: null, purchaseInvoiceRef: null, purchasePrice: null, supplierIsVatRegistered: null,
  supplierContactId: null, supplierLabel: null, valuationRefAmount: null, valuationRefId: null, valuationRefSource: null,
  valuationRefValuedAt: null, createdAt: NOW, updatedAt: NOW, version: 1,
}

// KAN-1055 (PRD-Stock FR-I-14: «show them on the grid and detail»): the stock detail's hero facts
// carry the days on the lot with the ageing colour, in the UI language; a pipeline car shows «—».
function renderTab(item: StockItemRead) {
  return render(
    <MantineProvider theme={testTheme} env="test">
      <QueryClientProvider client={new QueryClient()}>
        <AuthProvider>
          <TranslatedOverlayProvider>
            <MemoryRouter>
              <DetailsTab part="overview" item={item} locale="de-CH" onSaveField={vi.fn()} onReload={vi.fn()} />
            </MemoryRouter>
          </TranslatedOverlayProvider>
        </AuthProvider>
      </QueryClientProvider>
    </MantineProvider>,
  )
}

describe('DetailsTab — «Standtage» (KAN-1055)', () => {
  it('shows the days in stock with the ageing colour, named for a screen reader', () => {
    renderTab({ ...ITEM, daysInStock: 1234, ageingBucket: 'red' })
    const label = screen.getByText(i18n.t('stockDetail.spec.daysInStock'))
    expect(label).toBeInTheDocument()
    const value = screen.getByTestId('stock-detail-days-in-stock')
    expect(value).toHaveTextContent(/1.?234/)
    const dot = within(value).getByRole('img', { name: i18n.t('stockEnums.ageingBucket.red') })
    expect(dot).toHaveAttribute('data-bucket', 'red')
  })

  it.each(['de', 'fr', 'it', 'en'])('labels it in %s', async (language) => {
    await i18n.changeLanguage(language)
    renderTab({ ...ITEM, daysInStock: 12, ageingBucket: 'green' })
    const label = i18n.t('stockDetail.spec.daysInStock')
    expect(label).not.toBe('stockDetail.spec.daysInStock')
    expect(screen.getByText(label)).toBeInTheDocument()
  })

  it('shows «—» for a pipeline car, which has no days in stock', () => {
    renderTab({ ...ITEM, lifecycleStatus: 'pipeline', daysInStock: null, ageingBucket: null })
    expect(screen.queryByTestId('stock-detail-days-in-stock')).toBeNull()
    expect(screen.getByText(i18n.t('stockDetail.spec.daysInStock')).parentElement).toHaveTextContent('—')
  })
})
