// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MantineProvider } from '@mantine/core'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { AuthProvider } from '../../../../auth/AuthContext'
import { testTheme } from '../../../../test/testTheme'
import i18n from '../../../../i18n'
import { installFakeBackend } from '../../../../test/fakeBackend'
import { TranslatedOverlayProvider } from '../../../../test/TranslatedOverlayProvider'
import { DetailsTab } from './DetailsTab'
import type { StockItemRead } from '../../../../api/types'

// KAN-872: the tab asks the session whether the trade-in's valuation may be read.
beforeEach(() => {
  installFakeBackend([])
})

// KAN-920 (Anto, 2026-12-03, Q1) — any price was saved (an Effektivpreis of
// CHF 5'490'055'900 among them), a reserved car's price changed with no
// word, and «-500» became CHF 0.00. Now a price more than 3× or less than ⅓
// of the car's list or purchase price, or on a car a contract reserves, is
// asked about — warned, never refused — and one at or below zero is said at
// the field.

afterEach(() => {
  cleanup()
})

const NOW = '2026-10-01T09:00:00Z'
const ITEM: StockItemRead = {
  id: 's1', stockNumber: 'ST-1001', vehicleLabel: 'VW Golf GTI', vin: 'WVWZZZ1KZ00000001', vehicleId: null,
  condition: 'used', conditionChangeTargets: [], lifecycleStatus: 'in_stock', reservationState: 'none', ageingBucket: 'green',
  odometerKm: 12500, listPrice: '42500.00', effectivePrice: '41900.00', basePrice: null, bodyStyle: null,
  exteriorColour: null, firstRegistrationDate: '2021-04-01', inStockAt: NOW, leftStockAt: null, notForListingAt: null, notForListingBy: null, notForListingByLabel: null, isInvoiceable: true,
  locationId: null, locationLabel: null, notionalInputTaxAmount: null, notionalInputTaxApplicable: null,
  notionalInputTaxOverridden: false, notionalInputTaxRate: null, orderDate: null, expectedDelivery: null,
  pipelineRef: null, purchaseDate: null, purchaseInvoiceRef: null, purchasePrice: null, supplierIsVatRegistered: null,
  supplierContactId: null, supplierLabel: null, valuationRefAmount: null, valuationRefId: null, valuationRefSource: null,
  valuationRefValuedAt: null, createdAt: NOW, updatedAt: NOW, version: 1,
}

function renderTab(item: StockItemRead, onSaveField = vi.fn().mockResolvedValue(undefined)) {
  render(
    <MantineProvider theme={testTheme} env="test">
      <QueryClientProvider client={new QueryClient()}>
        <AuthProvider>
          <TranslatedOverlayProvider>
            <MemoryRouter>
              <DetailsTab part="overview" item={item} locale="de-CH" onSaveField={onSaveField} onReload={vi.fn()} />
            </MemoryRouter>
          </TranslatedOverlayProvider>
        </AuthProvider>
      </QueryClientProvider>
    </MantineProvider>,
  )
  return onSaveField
}

/** Opens the list price's inline editor in «Fahrzeugdaten», types `value` and presses Enter. KAN-1265 PR 14b
 * (ruling ww): the Effektivpreis is changed only in the hero's price card (`CarPriceInPlace`, its own checks);
 * on «Übersicht» the same checks guard the «Listenpreis». */
async function editListPrice(value: string) {
  const user = userEvent.setup()
  await user.click(within(screen.getByTestId('vehicle-data-listPrice')).getByText("CHF 42'500.00"))
  const editor = screen.getByRole('textbox')
  fireEvent.change(editor, { target: { value } })
  fireEvent.keyDown(editor, { key: 'Enter' })
}

describe('DetailsTab — a stock price is asked about, never refused (KAN-920)', () => {
  it('asks about a Listenpreis far from the list price it had and saves it once confirmed', async () => {
    const onSaveField = renderTab(ITEM)

    await editListPrice('5490055900')

    expect((await screen.findByTestId('price-check')).textContent).toBe(
      i18n.t('stockDetail.priceCheck.farFrom.listPrice', { price: "CHF 5'490'055'900.00", reference: "CHF 42'500.00" }),
    )
    expect(onSaveField).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole('button', { name: i18n.t('stockDetail.priceCheck.confirm') }))

    await vi.waitFor(() => expect(onSaveField).toHaveBeenCalledWith({ listPrice: '5490055900' }))
  })

  it('saves nothing when the dealer goes back, and says so at the field', async () => {
    const onSaveField = renderTab(ITEM)

    await editListPrice('100')
    await screen.findByTestId('price-check')
    fireEvent.click(screen.getByRole('button', { name: i18n.t('stockDetail.priceCheck.back') }))

    expect(await screen.findByText(i18n.t('stockDetail.priceCheck.notConfirmed'))).toBeInTheDocument()
    expect(onSaveField).not.toHaveBeenCalled()
  })

  it('asks nothing about a price near the list price', async () => {
    const onSaveField = renderTab(ITEM)

    await editListPrice('39900')

    await vi.waitFor(() => expect(onSaveField).toHaveBeenCalledWith({ listPrice: '39900' }))
    expect(screen.queryByTestId('price-check')).toBeNull()
  })

  it('names the contract that reserves the car, even for a plausible price', async () => {
    const onSaveField = renderTab({ ...ITEM, reservationState: 'reserved', reservedByContractId: 'k1', reservedByContractNumber: 'V-2026-0042' })

    await editListPrice('39900')

    expect((await screen.findByTestId('price-check')).textContent).toBe(
      i18n.t('stockDetail.priceCheck.reservedBy', { contract: 'V-2026-0042' }),
    )
    fireEvent.click(screen.getByRole('button', { name: i18n.t('stockDetail.priceCheck.confirm') }))
    await vi.waitFor(() => expect(onSaveField).toHaveBeenCalledWith({ listPrice: '39900' }))
  })

  it('says a price at or below zero at the field and sends nothing', async () => {
    const onSaveField = renderTab(ITEM)

    await editListPrice('-500')

    expect(await screen.findByText(i18n.t('apiRefusal.reasons.price_not_positive'))).toBeInTheDocument()
    expect(screen.queryByTestId('price-check')).toBeNull()
    expect(onSaveField).not.toHaveBeenCalled()
  })
})
