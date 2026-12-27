// @vitest-environment jsdom
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MantineProvider } from '@mantine/core'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { AuthProvider } from '../../../../auth/AuthContext'
import { testTheme } from '../../../../test/testTheme'
import i18n from '../../../../i18n'
import { TranslatedOverlayProvider } from '../../../../test/TranslatedOverlayProvider'
import { installFakeBackend } from '../../../../test/fakeBackend'
import { DetailsTab } from './DetailsTab'
import type { StockItemRead } from '../../../../api/types'

// KAN-872: the tab asks the session whether the trade-in's valuation may be read.
beforeEach(() => {
  installFakeBackend([])
})

// KAN-950 (Anto, 2026-12-03): the odometer (since KAN-949 the hero's, the page's one mileage) is the shared mileage field — a
// «-» or a decimal is refused in place (the text stays, nothing is saved), a value below the
// item's current reading names it and is saved only once confirmed.

const t = (key: string, options?: Record<string, unknown>) => i18n.t(key, options)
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

function renderTab(onSaveField: (patch: Record<string, unknown>) => Promise<void>, item: StockItemRead = ITEM) {
  render(
    // KAN-949: the tab links the car's vehicle record.
    <MemoryRouter>
      <MantineProvider theme={testTheme} env="test">
        <QueryClientProvider client={new QueryClient()}>
          <AuthProvider>
            <TranslatedOverlayProvider>
              <DetailsTab part="overview" item={item} locale="de-CH" onSaveField={onSaveField} onReload={vi.fn()} />
            </TranslatedOverlayProvider>
          </AuthProvider>
        </QueryClientProvider>
      </MantineProvider>
    </MemoryRouter>,
  )
}

describe('DetailsTab — the odometer takes the shared mileage field (KAN-950)', () => {
  it('refuses a minus sign in place and saves nothing', async () => {
    const onSaveField = vi.fn(async () => {})
    const user = userEvent.setup()
    renderTab(onSaveField)
    await user.click(screen.getByText("12'500 km")) // the one mileage on the page (KAN-949), inline-edited
    const field = screen.getByRole('textbox', { name: t('stockDetail.spec.odometerKm') })
    await user.clear(field)
    await user.type(field, '-5{Enter}')
    expect(field).toHaveValue('-5')
    expect(screen.getByText(t('common.mileage.invalid'))).toBeInTheDocument()
    await user.tab() // leaving the field saves nothing either
    expect(screen.getByRole('textbox', { name: t('stockDetail.spec.odometerKm') })).toHaveValue('-5')
    expect(onSaveField).not.toHaveBeenCalled()
  })

  it('a value below the current reading names it and is saved only once confirmed', async () => {
    const onSaveField = vi.fn(async () => {})
    const user = userEvent.setup()
    renderTab(onSaveField)
    await user.click(screen.getByText("12'500 km"))
    const field = screen.getByRole('textbox', { name: t('stockDetail.spec.odometerKm') })
    await user.clear(field)
    await user.type(field, '12000')
    expect(screen.getByTestId('mileage-below-last')).toHaveTextContent(t('common.mileage.belowLast', { last: "12'500 km" }))
    await user.keyboard('{Enter}')
    expect(screen.getByText(t('common.mileage.confirmMissing'))).toBeInTheDocument()
    expect(onSaveField).not.toHaveBeenCalled()

    await user.click(screen.getByRole('checkbox', { name: t('common.mileage.confirmLower', { km: "12'000 km" }) }))
    await user.keyboard('{Enter}')
    await waitFor(() => expect(onSaveField).toHaveBeenCalledWith({ odometerKm: 12000 }))
  })

  it("a bought car's record readings count: below its last reading asks, though above the item's own", async () => {
    // Review finding (KAN-950): the in-stock car's record holds a later reading than the item.
    const backend = installFakeBackend([
      { method: 'GET', match: /^\/vehicle-mdm\/v-1$/, handler: () => ({ id: 'v-1', vehicleNumber: 'F-000001' }) },
      {
        method: 'GET',
        match: /^\/vehicle-mdm\/v-1\/odometer-readings$/,
        handler: () => [
          { id: 'r1', value: 12500, readingDate: '2026-09-01', source: 'stock_purchase', implausible: false },
          { id: 'r2', value: 13400, readingDate: '2026-11-20', source: 'service_visit', implausible: false },
        ],
      },
    ])
    const onSaveField = vi.fn(async () => {})
    const user = userEvent.setup()
    renderTab(onSaveField, { ...ITEM, vehicleId: 'v-1' })
    await waitFor(() => expect(backend.callsTo(/odometer-readings$/, 'GET')).toHaveLength(1))
    await user.click(screen.getByText("12'500 km"))
    const field = screen.getByRole('textbox', { name: t('stockDetail.spec.odometerKm') })
    await user.clear(field)
    await user.type(field, '13000')
    expect(screen.getByTestId('mileage-below-last')).toHaveTextContent(t('common.mileage.belowLast', { last: "13'400 km" }))
    await user.keyboard('{Enter}')
    expect(onSaveField).not.toHaveBeenCalled()
  })
})
