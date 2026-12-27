// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { cleanup, screen, within } from '@testing-library/react'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend } from '../../../test/fakeBackend'
import type { StockItemRead } from '../../../api/types'
import { StockDetailPage } from './StockDetailPage'
import { StockListPage } from './StockListPage'

vi.mock('@tanstack/react-virtual', () => ({
  useVirtualizer: ({ count, estimateSize }: { count: number; estimateSize: () => number }) => {
    const size = estimateSize()
    return {
      getVirtualItems: () => Array.from({ length: count }, (_, index) => ({ index, key: index, start: index * size, size })),
      getTotalSize: () => count * size,
      measure: () => {},
    }
  },
}))

// KAN-924 — the stock detail's English said «Wagenbuch» (untranslated),
// «Evaluation» for the valuation the tab shows, and «Odometer» beside the
// configuration card's «Mileage» for the same figure. One term per field, in
// every language, and the same term on the configuration card.

const ID = 'st-1'
const ITEM: StockItemRead = {
  id: ID, stockNumber: 'S-000001', vehicleLabel: 'Skoda Octavia 2020', vin: 'TMBJJ7NE5L0123456', vehicleId: null,
  condition: 'used', conditionChangeTargets: [], lifecycleStatus: 'in_stock', reservationState: 'none', bodyStyle: null, exteriorColour: null,
  odometerKm: 48500, firstRegistrationDate: null, basePrice: null, listPrice: null, effectivePrice: null,
  notionalInputTaxApplicable: null, notionalInputTaxRate: null, notionalInputTaxAmount: null,
  notionalInputTaxOverridden: false, purchasePrice: null, purchaseDate: null, purchaseInvoiceRef: null,
  supplierContactId: null, supplierLabel: null, supplierIsVatRegistered: null, orderDate: null, expectedDelivery: null,
  inStockAt: '2026-03-02T10:00:00Z', leftStockAt: null, notForListingAt: null, notForListingBy: null, notForListingByLabel: null, pipelineRef: null, locationId: null, locationLabel: null,
  valuationRefId: null, valuationRefSource: null, valuationRefAmount: null, valuationRefValuedAt: null,
  isInvoiceable: true, version: 1, createdAt: '2026-03-01T00:00:00Z', updatedAt: '2026-03-01T00:00:00Z',
}

// KAN-927: «Offerten & Verträge» is the fifth tab with the Betrieb's sales module (the default session's).
const EXPECTED = {
  de: { tabs: ['Übersicht', 'Fotos & Inserat', 'Technik & Ausstattung', 'Wagenbuch', 'Bewertungen', 'Offerten & Verträge'], mileage: 'Kilometerstand' },
  fr: { tabs: ['Aperçu', 'Photos et annonce', 'Technique et équipement', 'Livre de bord', 'Évaluations', 'Offres et contrats'], mileage: 'Kilométrage' },
  it: { tabs: ['Panoramica', 'Foto e annuncio', 'Tecnica e dotazioni', 'Registro veicolo', 'Valutazioni', 'Offerte e contratti'], mileage: 'Chilometraggio' },
  en: { tabs: ['Overview', 'Photos & listing', 'Technical & equipment', 'Vehicle ledger', 'Valuations', 'Offers & contracts'], mileage: 'Mileage' },
} as const

afterEach(async () => {
  cleanup()
  await i18n.changeLanguage('de')
})

describe('StockDetailPage — one term per field, in every language (KAN-924)', () => {
  for (const lng of ['de', 'fr', 'it', 'en'] as const) {
    it(`names the tabs and the mileage (${lng})`, async () => {
      await i18n.changeLanguage(lng)
      installFakeBackend([
        { method: 'GET', match: new RegExp(`^/inventory/stock-items/${ID}$`), handler: () => ITEM },
        { method: 'GET', match: new RegExp(`^/inventory/stock-items/${ID}/ledger-entries$`), handler: () => ({ items: [] }) },
      ])
      renderWithProviders(
        <Routes>
          <Route path="/stock/:id" element={<StockDetailPage />} />
        </Routes>,
        { route: `/stock/${ID}` },
      )

      const tabs = await screen.findAllByRole('tab')
      expect(tabs.map((tab) => tab.textContent?.replace(/\d+$/, '').trim())).toEqual(EXPECTED[lng].tabs)
      // The hero's spec grid says the same word as the configuration card
      // (configurator.summary.mileage), and the figure carries its unit.
      // KAN-949: the page says the mileage once (the hero's, edited there).
      expect(i18n.t('configurator.summary.mileage')).toBe(EXPECTED[lng].mileage)
      const labels = screen.getAllByText(EXPECTED[lng].mileage)
      expect(labels).toHaveLength(1)
      expect(within(labels[0].parentElement as HTMLElement).getByText("48'500 km")).toBeInTheDocument()
      for (const stale of ['Odometer', 'Evaluation', 'Inventory', 'Inventaire']) {
        expect(screen.queryByText(stale)).not.toBeInTheDocument()
      }
    })
  }
})

describe('StockListPage — the mileage carries its unit, as on the detail (KAN-924)', () => {
  for (const lng of ['de', 'fr', 'it', 'en'] as const) {
    it(`shows «48'500 km» in the mileage column (${lng})`, async () => {
      await i18n.changeLanguage(lng)
      installFakeBackend([
        { match: /^\/inventory\/stock-items$/, handler: () => ({ items: [ITEM], nextCursor: null, total: 1, totalIsEstimate: false }) },
      ])
      renderWithProviders(<StockListPage />, { route: '/stock' })
      expect(await screen.findByText("48'500 km")).toBeInTheDocument()
      // KAN-1205: the list's heading is the drawing's short «km»; its full name stays the column's.
      expect(screen.getByRole('columnheader', { name: new RegExp(`^${i18n.t('stockList.columnsShort.odometerKm')}`, 'i') })).toBeInTheDocument()
    })
  }
})
