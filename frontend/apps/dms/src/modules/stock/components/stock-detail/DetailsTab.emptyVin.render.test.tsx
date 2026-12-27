// @vitest-environment jsdom
import { beforeEach, describe, expect, it, vi } from 'vitest'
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

// KAN-1123 (.claude/rules/ui-forms.md: «Empty reads as the italic empty-field label»): a stock
// item without a VIN shows the kit's italic «Nicht angegeben», as every other empty value does —
// not the same words in plain text.
describe('DetailsTab — an empty VIN (KAN-1123)', () => {
  // A bought car (KAN-1265 PR 14b: one not bought says the board's «noch offen, kommt mit dem Einkauf», below).
  const BOUGHT = { ...ITEM, purchaseDate: '2026-09-20', purchasePrice: '30000.00' }

  it('renders the kit empty-field label, italic', () => {
    renderTab({ ...BOUGHT, vin: null, tradeInVin: null })
    const value = within(screen.getByTestId('vehicle-data-identifier')).getByText(i18n.t('common.notSet'))
    expect(value).toHaveAttribute('data-empty-field')
    expect(value.style.fontStyle).toBe('italic')
  })

  it('says on a car not bought that the VIN comes with the purchase, as the board draws it (KAN-1265 PR 14b)', () => {
    renderTab({ ...ITEM, vin: null, tradeInVin: null })
    const row = screen.getByTestId('vehicle-data-identifier')
    expect(row).toHaveTextContent(i18n.t('stockDetail.spec.vin'))
    const value = within(row).getByText('noch offen, kommt mit dem Einkauf')
    expect(value).toHaveAttribute('data-empty-field')
  })

  it('renders an absent vehicle number the same way (found on the same tab)', () => {
    renderTab({ ...ITEM, vin: null, tradeInVin: null, vehicleId: null })
    const row = screen.getByTestId('vehicle-data-vehicleNumber')
    expect(row).toHaveTextContent(i18n.t('stockDetail.overview.vehicleData.vehicleNumber'))
    expect(within(row).getByText(i18n.t('common.notSet'))).toHaveAttribute('data-empty-field')
  })

  it('shows a VIN that is there as plain text', () => {
    renderTab(ITEM)
    const value = screen.getByText('WVWZZZ1KZ00000001')
    expect(value).not.toHaveAttribute('data-empty-field')
  })
})

// KAN-1113: a caller names its inline value for the field it edits, in the UI language.
describe('DetailsTab — inline values named for their field (KAN-1113)', () => {
  it.each(['de', 'fr', 'it', 'en'])('names the mileage value in %s', async (language) => {
    await i18n.changeLanguage(language)
    try {
      renderTab(ITEM)
      const name = i18n.t('common.editField', { field: i18n.t('stockDetail.spec.odometerKm') })
      expect(name).toContain(i18n.t('stockDetail.spec.odometerKm'))
      expect(name).not.toBe(i18n.t('stockDetail.spec.odometerKm'))
      expect(screen.getByRole('button', { name })).toHaveAttribute('tabindex', '0')
    } finally {
      await i18n.changeLanguage('de')
    }
  })
})

