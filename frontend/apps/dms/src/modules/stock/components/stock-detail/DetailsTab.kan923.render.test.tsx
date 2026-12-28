// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../../i18n'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { installFakeBackend } from '../../../../test/fakeBackend'
import { DetailsTab } from './DetailsTab'
import type { StockItemRead } from '../../../../api/types'

// KAN-923 (Anto, 2026-12-08, option 1) — on staging the stock car's
// «Listenpreis» and «Effektivpreis» were edited by clicking an empty «Nicht
// gesetzt», a pencil showing on hover only. Now: an editable value always shows
// its pencil and an empty price shows «Preis erfassen». The headline that carried
// its label is gone since KAN-1265 PR 14b (ruling ww): the hero says the price.

afterEach(async () => {
  await i18n.changeLanguage('de')
})

const NOW = '2026-12-07T09:00:00Z'
const ITEM: StockItemRead = {
  id: 's9', stockNumber: 'S-000009', vehicleLabel: 'VW Golf 8 GTI', vin: 'WVWZZZ1KZ00000009', vehicleId: null,
  condition: 'used', conditionChangeTargets: [], lifecycleStatus: 'in_stock', reservationState: 'none', ageingBucket: 'green',
  odometerKm: 12500, listPrice: null, effectivePrice: null, basePrice: null, bodyStyle: null,
  exteriorColour: null, firstRegistrationDate: '2021-04-01', inStockAt: NOW, leftStockAt: null, notForListingAt: null, notForListingBy: null, notForListingByLabel: null, isInvoiceable: true,
  locationId: null, locationLabel: null, notionalInputTaxAmount: null, notionalInputTaxApplicable: null,
  notionalInputTaxOverridden: false, notionalInputTaxRate: null, orderDate: null, expectedDelivery: null,
  pipelineRef: null, purchaseDate: null, purchaseInvoiceRef: null, purchasePrice: null, supplierIsVatRegistered: null,
  supplierContactId: null, supplierLabel: null, valuationRefAmount: null, valuationRefId: null, valuationRefSource: null,
  valuationRefValuedAt: null, createdAt: NOW, updatedAt: NOW, version: 1, configurationId: null,
}

function renderTab(item: StockItemRead) {
  installFakeBackend([])
  const onSaveField = vi.fn(async () => {})
  renderWithProviders(
    <DetailsTab part="overview" item={item} locale="de-CH" onSaveField={onSaveField} onReload={vi.fn()} />,
  )
  return onSaveField
}

/** «Fahrzeugdaten»'s row `id` (KAN-1265 PR 14b). */
const vehicleDataRow = (id: string): HTMLElement => screen.getByTestId(`vehicle-data-${id}`)

// KAN-1265 PR 14b (Anto, 27.12.2026, ruling ww): the Effektivpreis is said once, in the hero, and changed there
// («Preis ändern») — the headline under the tabs and the «Preise» card are gone. The list price is a row of
// «Fahrzeugdaten», edited in place as KAN-923 has it.
describe('Stock detail — the price is said once, in the hero (KAN-1265 PR 14b)', () => {
  it('has no headline and no Effektivpreis on «Übersicht», whatever the car carries', () => {
    renderTab({ ...ITEM, listPrice: '26500.00', effectivePrice: '24900.00' })
    expect(screen.queryByTestId('stock-detail-headline')).not.toBeInTheDocument()
    // Neither the row nor the card that held it (their texts are gone with them).
    expect(screen.queryByText('Effektivpreis')).not.toBeInTheDocument()
    expect(screen.queryByText("CHF 24'900.00")).not.toBeInTheDocument()
    expect(screen.queryByText('Kommerziell')).not.toBeInTheDocument()
  })
})

describe('Stock detail — an editable price shows that it is (KAN-923)', () => {
  it('shows «Preis erfassen» for an empty list price, never «Nicht angegeben», with its pencil at rest', () => {
    renderTab(ITEM)
    const row = vehicleDataRow('listPrice')
    expect(row).toHaveTextContent(i18n.t('stockDetail.overview.vehicleData.listPrice'))
    expect(within(row).getByText('Preis erfassen')).toBeInTheDocument()
    expect(within(row).queryByText(i18n.t('common.notSet'))).not.toBeInTheDocument()
    // No hover has happened: the pencil is there at rest.
    expect(row.querySelectorAll('[data-inline-edit-pencil]')).toHaveLength(1)
  })

  it('opens the CHF editor from «Preis erfassen»', async () => {
    const user = userEvent.setup()
    renderTab(ITEM)
    await user.click(within(vehicleDataRow('listPrice')).getByText('Preis erfassen'))
    expect(within(vehicleDataRow('listPrice')).getByRole('textbox')).toBeInTheDocument()
  })

  it('shows a set price with its pencil at rest', () => {
    renderTab({ ...ITEM, listPrice: '26500.00' })
    const row = vehicleDataRow('listPrice')
    expect(row).toHaveTextContent("CHF 26'500.00")
    expect(row.querySelectorAll('[data-inline-edit-pencil]')).toHaveLength(1)
  })

  // KAN-1797: the field left with only «-» saved an empty price.
  it('a lone «-» is refused at the list price and does not clear it; emptied, it does', async () => {
    const user = userEvent.setup()
    const onSaveField = renderTab({ ...ITEM, listPrice: '26500.00' })
    const row = within(vehicleDataRow('listPrice'))
    await user.click(row.getByText("CHF 26'500.00"))
    await user.clear(row.getByRole('textbox'))
    await user.keyboard('-')
    await user.tab()
    expect(await row.findByText('Noch keine gültige Zahl')).toBeInTheDocument()
    expect(onSaveField).not.toHaveBeenCalled()

    await user.clear(row.getByRole('textbox'))
    await user.keyboard('{Enter}')
    await waitFor(() => expect(onSaveField).toHaveBeenCalledExactlyOnceWith({ listPrice: null }))
  })

  it('says «Preis erfassen» in every language', async () => {
    const expected = { de: 'Preis erfassen', fr: 'Saisir le prix', it: 'Inserisci il prezzo', en: 'Enter price' }
    for (const [lng, text] of Object.entries(expected)) {
      await i18n.loadLanguages(lng)
      expect(i18n.getFixedT(lng)('stockDetail.commercial.enterPrice')).toBe(text)
    }
  })
})
