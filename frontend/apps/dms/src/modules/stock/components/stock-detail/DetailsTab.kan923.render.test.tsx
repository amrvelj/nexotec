// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../../i18n'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { installFakeBackend } from '../../../../test/fakeBackend'
import { DetailsTab } from './DetailsTab'
import type { StockItemRead } from '../../../../api/types'

// KAN-923 (Anto, 2026-12-08, option 1) — on staging the stock car's
// «Listenpreis» and «Effektivpreis» were edited by clicking an empty «Nicht
// gesetzt», a pencil showing on hover only, and the headline under the tabs
// read «Nicht gesetzt» with no label. Now: an editable value always shows its
// pencil, an empty price shows «Preis erfassen», and the headline carries its
// label («Effektivpreis: —» / «Effektivpreis: CHF 24'900.00»).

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
  renderWithProviders(
    <DetailsTab item={item} locale="de-CH" onSaveField={vi.fn(async () => {})} onReload={vi.fn()} onRecordPurchase={vi.fn(async () => {})} />,
  )
}

/** The commercial card's row whose label is `label`. */
function commercialRow(label: string): HTMLElement {
  const card = screen.getByText(i18n.t('stockDetail.commercial.title')).parentElement!.parentElement as HTMLElement
  return within(card).getByText(label).parentElement as HTMLElement
}

describe('Stock detail — the price headline carries its label (KAN-923)', () => {
  it('reads «Effektivpreis: —» on a car with no price at all', () => {
    renderTab(ITEM)
    expect(screen.getByTestId('stock-detail-headline')).toHaveTextContent(/^Effektivpreis: —$/)
    expect(screen.getByTestId('stock-detail-headline')).not.toHaveTextContent(i18n.t('common.notSet'))
  })

  it("reads «Effektivpreis: CHF 24'900.00» once a selling price is built", () => {
    renderTab({ ...ITEM, effectivePrice: '24900.00' })
    expect(screen.getByTestId('stock-detail-headline')).toHaveTextContent(/^Effektivpreis: CHF 24'900\.00$/)
  })

  it('names the list price when it is the headline, with its caption (KAN-359)', () => {
    renderTab({ ...ITEM, listPrice: '26500.00' })
    const headline = screen.getByTestId('stock-detail-headline')
    expect(headline).toHaveTextContent(/^Listenpreis: CHF 26'500\.00/)
    expect(headline).toHaveTextContent(i18n.t('stockDetail.headline.listPriceCaption'))
    // The label names it; the caption only says why — «Listenpreis» once, not twice.
    expect(headline.textContent?.match(/Listenpreis/g)).toHaveLength(1)
  })

  it('says the label in the UI language — French puts its space before the colon', async () => {
    await i18n.changeLanguage('fr')
    renderTab(ITEM)
    expect(screen.getByTestId('stock-detail-headline')).toHaveTextContent(/^Prix effectif : —$/)
  })
})

describe('Stock detail — an editable price shows that it is (KAN-923)', () => {
  it('shows «Preis erfassen» for an empty list and effective price, never «Nicht angegeben», each with its pencil at rest', () => {
    renderTab(ITEM)
    for (const label of [i18n.t('stockDetail.commercial.listPrice'), i18n.t('stockDetail.commercial.effectivePrice')]) {
      const row = commercialRow(label)
      expect(within(row).getByText('Preis erfassen')).toBeInTheDocument()
      expect(within(row).queryByText(i18n.t('common.notSet'))).not.toBeInTheDocument()
      // No hover has happened: the pencil is there at rest.
      expect(row.querySelectorAll('[data-inline-edit-pencil]')).toHaveLength(1)
    }
  })

  it('opens the CHF editor from «Preis erfassen»', async () => {
    const user = userEvent.setup()
    renderTab(ITEM)
    await user.click(within(commercialRow(i18n.t('stockDetail.commercial.listPrice'))).getByText('Preis erfassen'))
    expect(within(commercialRow(i18n.t('stockDetail.commercial.listPrice'))).getByRole('textbox')).toBeInTheDocument()
  })

  it('shows a set price with its pencil at rest', () => {
    renderTab({ ...ITEM, listPrice: '26500.00' })
    const row = commercialRow(i18n.t('stockDetail.commercial.listPrice'))
    expect(row).toHaveTextContent("CHF 26'500.00")
    expect(row.querySelectorAll('[data-inline-edit-pencil]')).toHaveLength(1)
  })

  it('says «Preis erfassen» in every language', async () => {
    const expected = { de: 'Preis erfassen', fr: 'Saisir le prix', it: 'Inserisci il prezzo', en: 'Enter price' }
    for (const [lng, text] of Object.entries(expected)) {
      await i18n.loadLanguages(lng)
      expect(i18n.getFixedT(lng)('stockDetail.commercial.enterPrice')).toBe(text)
    }
  })
})
