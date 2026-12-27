// @vitest-environment jsdom
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { cleanup, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../../i18n'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { ALL_ENTITLEMENTS, installFakeBackend, type FakeRoute } from '../../../../test/fakeBackend'
import type { DeleteBlocker, StockItemHistoryEntryRead, StockItemRead, WebsiteListingRead } from '../../../../api/types'
import { StockDetailPage } from '../../pages/StockDetailPage'
import { CarHistory } from './CarHistory'
import { PublishingTab } from './PublishingTab'
import { WebsiteListingCard } from './WebsiteListingCard'

// KAN-1265 PR 7: the car page's «Verlauf» — the Details tab's last block, every entry oldest first,
// the day in a fixed column and what happened in the user's language (the server sends no sentence).

const ID = 'st-hist'
const CAR: StockItemRead = {
  id: ID, stockNumber: 'S-000296', vehicleLabel: 'Škoda Kodiaq 2.0 TDI', vin: 'TMBJJ7NS5L8012345', vehicleId: null,
  condition: 'used', conditionChangeTargets: [], lifecycleStatus: 'in_stock', reservationState: 'none', bodyStyle: null, exteriorColour: null,
  odometerKm: 74800, firstRegistrationDate: '2021-03-15', basePrice: null, listPrice: null, effectivePrice: null,
  notionalInputTaxApplicable: null, notionalInputTaxRate: null, notionalInputTaxAmount: null,
  notionalInputTaxOverridden: false, purchasePrice: '28400.00', purchaseDate: '2026-11-02', purchaseInvoiceRef: null,
  supplierContactId: null, supplierLabel: null, supplierIsVatRegistered: null, orderDate: null, expectedDelivery: null,
  inStockAt: '2026-11-02T10:00:00Z', leftStockAt: null, notForListingAt: null, notForListingBy: null, notForListingByLabel: null, pipelineRef: null, locationId: null, locationLabel: null,
  valuationRefId: null, valuationRefSource: null, valuationRefAmount: null, valuationRefValuedAt: null,
  isInvoiceable: true, version: 3, createdAt: '2026-10-30T10:00:00Z', updatedAt: '2026-12-20T09:00:00Z',
}

const NONE = {
  intakeKind: null, purchaseDate: null, supplierLabel: null, costBasis: null, reason: null,
  fromCondition: null, toCondition: null, channel: null, fromVin: null, toVin: null, configurationLabel: null,
  supplierIsVatRegistered: null, notionalInputTaxAmount: null, notionalInputTaxApplicable: null,
  fromPrice: null, toPrice: null, publishedOn: null, photoCount: null,
}
const entry = (id: string, occurredAt: string, kind: StockItemHistoryEntryRead['kind'], actor: string | null, label: string | null, params: Partial<StockItemHistoryEntryRead['params']> = {}): StockItemHistoryEntryRead => ({
  id, occurredAt, kind, actorId: actor, actorLabel: label, params: { ...NONE, ...params },
})
const INTAKE = entry(ID, '2026-10-30T10:00:00Z', 'intake', 'u-peter', 'Peter Keller', { intakeKind: 'manual' })
const BOOKED = entry('a-1', '2026-11-02T09:00:00Z', 'purchase_booked', 'u-peter', 'Peter Keller', {
  purchaseDate: '2026-11-02', supplierLabel: 'Auto Zentrum Aarau AG', costBasis: '29050.00',
})

function install(history: () => StockItemHistoryEntryRead[], extra: FakeRoute[] = []) {
  const page = { items: [], nextCursor: null, total: 0, totalIsEstimate: false }
  let car = CAR
  let website: WebsiteListingRead = { stockItemId: ID, isListed: false, listedAt: null, unlistedAt: null, version: 1, blockingConditions: [], listingChecks: [] }
  const routes: FakeRoute[] = [
    ...extra,
    {
      method: 'GET',
      match: /\/auth\/me$/,
      handler: () => ({
        user: { id: 'u-1', firstName: 'Mia', lastName: 'Muster', email: 'mia@example.ch', accessRoles: ['sales'], isDealerManager: false },
        activeDealership: { id: 'dealership-1', legalName: 'Test Motors AG' },
        memberships: [{ id: 'dealership-1', legalName: 'Test Motors AG' }],
        entitlements: ALL_ENTITLEMENTS,
        writableCapabilities: ['stock_items', 'stock_acquisition', 'marketplace_publishing', 'sales_offers', 'sales_contracts'],
      }),
    },
    { method: 'GET', match: /\/me\/preferences\//, handler: () => ({ payload: {} }) },
    { method: 'GET', match: /\/reference-data/, handler: () => ({ items: [], nextCursor: null }) },
    { method: 'GET', match: new RegExp(`^/inventory/stock-items/${ID}$`), handler: () => car },
    { method: 'GET', match: new RegExp(`^/inventory/stock-items/${ID}/history$`), handler: () => ({ items: history() }) },
    {
      method: 'POST',
      match: new RegExp(`^/inventory/stock-items/${ID}/not-for-listing$`),
      handler: () => (car = { ...car, notForListingAt: new Date().toISOString(), notForListingBy: 'u-1', notForListingByLabel: 'Mia Muster', version: car.version + 1 }),
    },
    { method: 'GET', match: new RegExp(`^/inventory/stock-items/${ID}/ledger-entries$`), handler: () => ({ items: [] }) },
    { method: 'GET', match: new RegExp(`^/inventory/stock-items/${ID}/media$`), handler: () => [] },
    { method: 'GET', match: new RegExp(`^/inventory/stock-items/${ID}/equipment$`), handler: () => ({ ausstattungCodes: [], extras: [], eigenschaften: [] }) },
    {
      method: 'GET',
      match: new RegExp(`^/inventory/stock-items/${ID}/publishing/autoscout24$`),
      handler: () => ({ state: 'not_published', blockingConditions: [], listingChecks: [] }),
    },
    { method: 'POST', match: new RegExp(`^/inventory/stock-items/${ID}/publishing/autoscout24/publish$`), handler: () => ({}) },
    { method: 'GET', match: new RegExp(`^/inventory/stock-items/${ID}/website-listing$`), handler: () => website },
    {
      method: 'POST',
      match: new RegExp(`^/inventory/stock-items/${ID}/website-listing/publish$`),
      handler: () => (website = { ...website, isListed: true, listedAt: new Date().toISOString(), version: website.version + 1 }),
    },
    { method: 'GET', match: /^\/sales\/offers$/, handler: () => page },
    { method: 'GET', match: /^\/sales\/contracts$/, handler: () => page },
  ]
  return installFakeBackend(routes)
}

function renderPage() {
  renderWithProviders(
    <Routes>
      <Route path="/stock/:id" element={<StockDetailPage />} />
    </Routes>,
    { route: `/stock/${ID}` },
  )
}

const card = () => screen.findByRole('region', { name: 'Verlauf' })
const rows = (region: HTMLElement) => within(region).getAllByRole('listitem').map((row) => row.textContent)

afterEach(() => cleanup())

describe('CarHistory — the car page\'s «Verlauf» (KAN-1265 PR 7)', () => {
  it('shows every entry oldest first, the day in its column, in German sentences', async () => {
    install(() => [
      INTAKE,
      BOOKED,
      entry('a-2', '2026-11-20T09:00:00Z', 'purchase_storno', 'u-peter', 'Peter Keller', { reason: 'Falscher Lieferant' }),
      entry('a-3', '2026-11-21T09:00:00Z', 'condition_changed', 'u-peter', 'Peter Keller', { fromCondition: 'new', toCondition: 'demo', reason: 'Vorführwagen' }),
      entry('a-4', '2026-11-22T09:00:00Z', 'not_for_listing_marked', 'u-peter', 'Peter Keller'),
      entry('a-5', '2026-11-23T09:00:00Z', 'not_for_listing_undone', 'u-peter', 'Peter Keller'),
      entry('a-6', '2026-11-24T09:00:00Z', 'not_for_listing_cleared', 'u-peter', 'Peter Keller', { channel: 'autoscout24' }),
      entry('a-7', '2026-11-25T09:00:00Z', 'not_for_listing_cleared', 'u-peter', 'Peter Keller', { channel: 'website' }),
    ])
    renderPage()

    const region = await card()
    expect(within(region).getByText('Verlauf')).toBeInTheDocument()
    expect(rows(region)).toEqual([
      '30.10.2026Aufgenommen von Peter Keller',
      "02.11.2026Einkauf gebucht auf den 02.11.2026: von Auto Zentrum Aarau AG, Kostenbasis CHF 29'050.00 (Peter Keller)",
      '20.11.2026Einkauf storniert: Falscher Lieferant (Peter Keller)',
      '21.11.2026Zustand von Neu auf Vorführwagen geändert: Vorführwagen (Peter Keller)',
      '22.11.2026«Nicht inserieren» gewählt (Peter Keller)',
      '23.11.2026«Nicht inserieren» zurückgenommen (Peter Keller)',
      '24.11.2026«Nicht inserieren» aufgehoben: auf AutoScout24 publiziert (Peter Keller)',
      '25.11.2026«Nicht inserieren» aufgehoben: auf der eigenen Website publiziert (Peter Keller)',
    ])
  })

  // KAN-1265 PR 8a: the other changes Stock already audits, in Anto's words of 23.12.2026.
  const AUDITED = [
    entry('b-1', '2026-11-01T09:00:00Z', 'vin_corrected_at_purchase', 'u-peter', 'Peter Keller', { fromVin: 'WVWZZZ1KZAW000001', toVin: 'WVWZZZ1KZAW000002' }),
    entry('b-2', '2026-11-02T09:00:00Z', 'supplier_vat_status_overridden', 'u-peter', 'Peter Keller', { supplierIsVatRegistered: true }),
    entry('b-3', '2026-11-03T09:00:00Z', 'supplier_vat_status_overridden', 'u-peter', 'Peter Keller', { supplierIsVatRegistered: false }),
    entry('b-4', '2026-11-04T09:00:00Z', 'notional_input_tax_override', 'u-peter', 'Peter Keller', { notionalInputTaxApplicable: true, notionalInputTaxAmount: '1498.61', reason: 'Satz korrigiert' }),
    entry('b-5', '2026-11-05T09:00:00Z', 'vin_corrected', 'u-peter', 'Peter Keller', { fromVin: 'WVWZZZ1KZAW000002', toVin: 'WVWZZZ1KZAW000003', reason: 'Tippfehler' }),
    entry('b-6', '2026-11-06T09:00:00Z', 'configuration_attached', 'u-peter', 'Peter Keller', { configurationLabel: 'Škoda Octavia Combi' }),
    entry('b-7', '2026-11-07T09:00:00Z', 'vehicle_merged', null, null, { fromVin: 'WVWZZZ1KZAW000003', toVin: 'WVWZZZ1KZAW000009' }),
  ]

  it('words the VIN corrections, the configuration, the two overrides and the vehicle merge', async () => {
    install(() => [INTAKE, ...AUDITED])
    renderPage()

    expect(rows(await card()).slice(1)).toEqual([
      '01.11.2026VIN beim Einkauf von WVWZZZ1KZAW000001 auf WVWZZZ1KZAW000002 korrigiert (Peter Keller)',
      '02.11.2026Verkäufer als MWST-pflichtig erfasst (Peter Keller)',
      '03.11.2026Verkäufer als nicht MWST-pflichtig erfasst (Peter Keller)',
      "04.11.2026Fiktiver Vorsteuerabzug angepasst: CHF 1'498.61 (Satz korrigiert) (Peter Keller)",
      '05.11.2026VIN von WVWZZZ1KZAW000002 auf WVWZZZ1KZAW000003 korrigiert: Tippfehler (Peter Keller)',
      '06.11.2026Konfiguration Škoda Octavia Combi zugeordnet (Peter Keller)',
      '07.11.2026Fahrzeugakte zusammengeführt, VIN WVWZZZ1KZAW000009 (System)',
    ])
  })

  it('leaves the notional input tax amount out when it is withheld or none, the reason stays; a VIN correction without a reason gives none', async () => {
    install(() => [
      INTAKE,
      entry('b-1', '2026-11-04T09:00:00Z', 'notional_input_tax_override', 'u-peter', 'Peter Keller', { notionalInputTaxApplicable: true, reason: 'Satz korrigiert' }),
      entry('b-0', '2026-11-04T10:00:00Z', 'notional_input_tax_override', 'u-peter', 'Peter Keller', { notionalInputTaxApplicable: false, reason: 'Händler MWST-pflichtig' }),
      entry('b-3', '2026-11-08T09:00:00Z', 'vin_corrected', 'u-peter', 'Peter Keller', { fromVin: 'WVWZZZ1KZAW000002', toVin: 'WVWZZZ1KZAW000003' }),
    ])
    renderPage()

    expect(rows(await card()).slice(1)).toEqual([
      '04.11.2026Fiktiver Vorsteuerabzug angepasst (Satz korrigiert) (Peter Keller)',
      '04.11.2026Fiktiver Vorsteuerabzug entfernt (Händler MWST-pflichtig) (Peter Keller)',
      '08.11.2026VIN von WVWZZZ1KZAW000002 auf WVWZZZ1KZAW000003 korrigiert (Peter Keller)',
    ])
  })

  it.each([
    ['fr', [
      'VIN corrigé à l\'achat de WVWZZZ1KZAW000001 en WVWZZZ1KZAW000002 (Peter Keller)',
      'Vendeur enregistré comme assujetti à la TVA (Peter Keller)',
      'Vendeur enregistré comme non assujetti à la TVA (Peter Keller)',
      "Déduction fictive de l'impôt préalable adaptée : CHF 1'498.61 (Satz korrigiert) (Peter Keller)",
      'VIN corrigé de WVWZZZ1KZAW000002 en WVWZZZ1KZAW000003 : Tippfehler (Peter Keller)',
      'Configuration Škoda Octavia Combi attribuée (Peter Keller)',
      'Fiche véhicule fusionnée, VIN WVWZZZ1KZAW000009 (Système)',
    ]],
    ['it', [
      "VIN corretto all'acquisto da WVWZZZ1KZAW000001 a WVWZZZ1KZAW000002 (Peter Keller)",
      "Venditore registrato come assoggettato all'IVA (Peter Keller)",
      "Venditore registrato come non assoggettato all'IVA (Peter Keller)",
      "Deduzione fittizia dell'imposta precedente adeguata: CHF 1'498.61 (Satz korrigiert) (Peter Keller)",
      'VIN corretto da WVWZZZ1KZAW000002 a WVWZZZ1KZAW000003: Tippfehler (Peter Keller)',
      'Configurazione Škoda Octavia Combi assegnata (Peter Keller)',
      'Anagrafica veicolo unita, VIN WVWZZZ1KZAW000009 (Sistema)',
    ]],
    ['en', [
      'VIN corrected at purchase from WVWZZZ1KZAW000001 to WVWZZZ1KZAW000002 (Peter Keller)',
      'Seller recorded as VAT registered (Peter Keller)',
      'Seller recorded as not VAT registered (Peter Keller)',
      "Notional input tax adjusted: CHF 1'498.61 (Satz korrigiert) (Peter Keller)",
      'VIN corrected from WVWZZZ1KZAW000002 to WVWZZZ1KZAW000003: Tippfehler (Peter Keller)',
      'Configuration Škoda Octavia Combi assigned (Peter Keller)',
      'Vehicle record merged, VIN WVWZZZ1KZAW000009 (System)',
    ]],
  ])('words them in %s too', async (language, sentences) => {
    install(() => [INTAKE, ...AUDITED])
    await i18n.loadLanguages(language)
    await i18n.changeLanguage(language)
    try {
      renderWithProviders(<CarHistory stockItemId={ID} locale="de-CH" />)
      const texts = (await screen.findByTestId('car-history')).querySelectorAll('li')
      expect([...texts].slice(1).map((row) => row.textContent?.slice('dd.mm.yyyy'.length))).toEqual(sentences)
    } finally {
      await i18n.changeLanguage('de')
    }
  })

  it.each([
    ['fr', "Déduction fictive de l'impôt préalable supprimée (Händler MWST-pflichtig) (Peter Keller)"],
    ['it', "Deduzione fittizia dell'imposta precedente rimossa (Händler MWST-pflichtig) (Peter Keller)"],
    ['en', 'Notional input tax removed (Händler MWST-pflichtig) (Peter Keller)'],
  ])('words a notional input tax switched off in %s', async (language, sentence) => {
    install(() => [
      INTAKE,
      entry('b-0', '2026-11-04T10:00:00Z', 'notional_input_tax_override', 'u-peter', 'Peter Keller', { notionalInputTaxApplicable: false, reason: 'Händler MWST-pflichtig' }),
    ])
    await i18n.loadLanguages(language)
    await i18n.changeLanguage(language)
    try {
      renderWithProviders(<CarHistory stockItemId={ID} locale="de-CH" />)
      const texts = (await screen.findByTestId('car-history')).querySelectorAll('li')
      expect([...texts].slice(1).map((row) => row.textContent?.slice('dd.mm.yyyy'.length))).toEqual([sentence])
    } finally {
      await i18n.changeLanguage('de')
    }
  })

  // KAN-1265 PR 8b: the price, listing and photo writes; the board's words where it has them.
  const WRITES = [
    entry('c-1', '2026-12-01T09:00:00Z', 'sale_price_changed', 'u-marco', 'Marco Bernasconi', { toPrice: '19900.00', publishedOn: [] }),
    entry('c-2', '2026-12-02T09:00:00Z', 'listing_published', 'u-anna', 'Anna Meier', { channel: 'autoscout24' }),
    entry('c-3', '2026-12-03T09:00:00Z', 'sale_price_changed', 'u-marco', 'Marco Bernasconi', { fromPrice: '19900.00', toPrice: '18900.00', publishedOn: ['autoscout24'] }),
    entry('c-4', '2026-12-04T09:00:00Z', 'listing_withdrawn', 'u-anna', 'Anna Meier', { channel: 'autoscout24' }),
    entry('c-5', '2026-12-05T09:00:00Z', 'sale_price_changed', 'u-marco', 'Marco Bernasconi', { fromPrice: '18900.00', toPrice: '18500.00', publishedOn: [] }),
    entry('c-6', '2026-12-06T09:00:00Z', 'website_listed', 'u-anna', 'Anna Meier'),
    entry('c-7', '2026-12-07T09:00:00Z', 'website_unlisted', null, null),
    entry('c-8', '2026-12-08T09:00:00Z', 'photos_added', 'u-peter', 'Peter Keller', { photoCount: 14 }),
    entry('c-9', '2026-12-09T09:00:00Z', 'photos_added', 'u-peter', 'Peter Keller', { photoCount: 1 }),
    entry('c-10', '2026-12-10T09:00:00Z', 'photos_removed', 'u-peter', 'Peter Keller', { photoCount: 3 }),
    entry('c-11', '2026-12-11T09:00:00Z', 'photos_reordered', 'u-peter', 'Peter Keller', { photoCount: 2 }),
  ]

  it('words the price, the listings and the photos, a day\'s photos as one row with their count', async () => {
    install(() => [INTAKE, ...WRITES])
    renderPage()

    expect(rows(await card()).slice(1)).toEqual([
      "01.12.2026Verkaufspreis CHF 19'900.00 gesetzt (Marco Bernasconi)",
      '02.12.2026Auf AutoScout24 publiziert (Anna Meier)',
      "03.12.2026Verkaufspreis von CHF 19'900.00 auf CHF 18'900.00 geändert, Inserat aktualisiert (Marco Bernasconi)",
      '04.12.2026Inserat auf AutoScout24 zurückgezogen (Anna Meier)',
      "05.12.2026Verkaufspreis von CHF 18'900.00 auf CHF 18'500.00 geändert (Marco Bernasconi)",
      '06.12.2026Auf der eigenen Website publiziert (Anna Meier)',
      '07.12.2026Von der eigenen Website genommen (System)',
      '08.12.202614 Fotos hinzugefügt (Peter Keller)',
      '09.12.20261 Foto hinzugefügt (Peter Keller)',
      '10.12.20263 Fotos entfernt (Peter Keller)',
      '11.12.2026Fotos neu geordnet (Peter Keller)',
    ])
  })

  it.each([
    ['fr', [
      "Prix de vente fixé à CHF 19'900.00 (Marco Bernasconi)",
      'Publié sur AutoScout24 (Anna Meier)',
      "Prix de vente modifié de CHF 19'900.00 à CHF 18'900.00, annonce mise à jour (Marco Bernasconi)",
      "Annonce retirée d'AutoScout24 (Anna Meier)",
      "Prix de vente modifié de CHF 18'900.00 à CHF 18'500.00 (Marco Bernasconi)",
      "Publié sur le site web propre de l'entreprise (Anna Meier)",
      "Retiré du site web propre de l'entreprise (Système)",
      '14 photos ajoutées (Peter Keller)',
      '1 photo ajoutée (Peter Keller)',
      '3 photos supprimées (Peter Keller)',
      'Photos réordonnées (Peter Keller)',
    ]],
    ['it', [
      "Prezzo di vendita impostato a CHF 19'900.00 (Marco Bernasconi)",
      'Pubblicato su AutoScout24 (Anna Meier)',
      "Prezzo di vendita modificato da CHF 19'900.00 a CHF 18'900.00, annuncio aggiornato (Marco Bernasconi)",
      'Annuncio ritirato da AutoScout24 (Anna Meier)',
      "Prezzo di vendita modificato da CHF 18'900.00 a CHF 18'500.00 (Marco Bernasconi)",
      "Pubblicato sul sito web proprio dell'azienda (Anna Meier)",
      "Tolto dal sito web proprio dell'azienda (Sistema)",
      '14 foto aggiunte (Peter Keller)',
      '1 foto aggiunta (Peter Keller)',
      '3 foto rimosse (Peter Keller)',
      'Foto riordinate (Peter Keller)',
    ]],
    ['en', [
      "Selling price set to CHF 19'900.00 (Marco Bernasconi)",
      'Published on AutoScout24 (Anna Meier)',
      "Selling price changed from CHF 19'900.00 to CHF 18'900.00, listing updated (Marco Bernasconi)",
      'Listing withdrawn from AutoScout24 (Anna Meier)',
      "Selling price changed from CHF 18'900.00 to CHF 18'500.00 (Marco Bernasconi)",
      "Published on the business's own website (Anna Meier)",
      "Taken off the business's own website (System)",
      '14 photos added (Peter Keller)',
      '1 photo added (Peter Keller)',
      '3 photos removed (Peter Keller)',
      'Photos reordered (Peter Keller)',
    ]],
  ])('words the price, listing and photo entries in %s too', async (language, sentences) => {
    install(() => [INTAKE, ...WRITES])
    await i18n.loadLanguages(language)
    await i18n.changeLanguage(language)
    try {
      renderWithProviders(<CarHistory stockItemId={ID} locale="de-CH" />)
      const texts = (await screen.findByTestId('car-history')).querySelectorAll('li')
      expect([...texts].slice(1).map((row) => row.textContent?.slice('dd.mm.yyyy'.length))).toEqual(sentences)
    } finally {
      await i18n.changeLanguage('de')
    }
  })

  // Anto, 23.12.2026: a cleared price reads «Verkaufspreis CHF {alt} entfernt», in his words exactly: the board's
  // «, Inserat aktualisiert» belongs to «… geändert» only, so a removal never carries it, listed or not.
  it.each([
    ['de', "Verkaufspreis CHF 18'900.00 entfernt (Marco Bernasconi)"],
    ['fr', "Prix de vente de CHF 18'900.00 supprimé (Marco Bernasconi)"],
    ['it', "Prezzo di vendita di CHF 18'900.00 rimosso (Marco Bernasconi)"],
    ['en', "Selling price of CHF 18'900.00 removed (Marco Bernasconi)"],
  ])('words a cleared price in %s, never with the listing clause', async (language, cleared) => {
    install(() => [
      INTAKE,
      entry('c-1', '2026-12-05T09:00:00Z', 'sale_price_changed', 'u-marco', 'Marco Bernasconi', { fromPrice: '18900.00', publishedOn: [] }),
      entry('c-2', '2026-12-06T09:00:00Z', 'sale_price_changed', 'u-marco', 'Marco Bernasconi', { fromPrice: '18900.00', publishedOn: ['autoscout24'] }),
    ])
    await i18n.loadLanguages(language)
    await i18n.changeLanguage(language)
    try {
      renderWithProviders(<CarHistory stockItemId={ID} locale="de-CH" />)
      const texts = (await screen.findByTestId('car-history')).querySelectorAll('li')
      expect([...texts].slice(1).map((row) => row.textContent?.slice('dd.mm.yyyy'.length))).toEqual([cleared, cleared])
    } finally {
      await i18n.changeLanguage('de')
    }
  })

  it('names another marketplace by its code', async () => {
    install(() => [
      INTAKE,
      entry('c-1', '2026-12-02T09:00:00Z', 'listing_published', 'u-anna', 'Anna Meier', { channel: 'mobile_de' }),
      entry('c-2', '2026-12-03T09:00:00Z', 'listing_withdrawn', 'u-anna', 'Anna Meier', { channel: 'mobile_de' }),
    ])
    renderPage()

    expect(rows(await card()).slice(1)).toEqual([
      '02.12.2026Auf mobile_de publiziert (Anna Meier)',
      '03.12.2026Inserat auf mobile_de zurückgezogen (Anna Meier)',
    ])
  })

  it('leaves the cost basis out of the purchase sentence when it is withheld', async () => {
    install(() => [INTAKE, { ...BOOKED, params: { ...BOOKED.params, costBasis: null } }])
    renderPage()

    expect(rows(await card())[1]).toBe('02.11.2026Einkauf gebucht auf den 02.11.2026: von Auto Zentrum Aarau AG (Peter Keller)')
  })

  it('names nobody on an intake a contract made: «Für einen Vertrag aufgenommen», never «(System)»', async () => {
    install(() => [entry(ID, '2026-12-08T10:00:00Z', 'intake', null, null, { intakeKind: 'contract' })])
    renderPage()

    expect(rows(await card())).toEqual(['08.12.2026Für einen Vertrag aufgenommen'])
  })

  it('says «System» for a write without a user, «Unbekannter Benutzer» for a name not known, and a trade-in nameless', async () => {
    install(() => [
      entry(ID, '2026-12-08T10:00:00Z', 'intake', null, null, { intakeKind: 'trade_in' }),
      entry('a-1', '2026-12-09T10:00:00Z', 'condition_changed', null, null, { fromCondition: 'new', toCondition: 'demo', reason: 'Import' }),
      entry('a-2', '2026-12-10T10:00:00Z', 'not_for_listing_marked', 'u-gone', null),
    ])
    renderPage()

    expect(rows(await card())).toEqual([
      '08.12.2026Als Eintausch aufgenommen',
      '09.12.2026Zustand von Neu auf Vorführwagen geändert: Import (System)',
      '10.12.2026«Nicht inserieren» gewählt (Unbekannter Benutzer)',
    ])
  })

  // A car taken in at the Stock list (`manual`) names who took it in; the two ways it cannot.
  it.each([
    ['without a user, a bare «Aufgenommen»', null, '08.12.2026Aufgenommen'],
    ['by a user not named here, «Aufgenommen (Unbekannter Benutzer)»', 'u-gone', '08.12.2026Aufgenommen (Unbekannter Benutzer)'],
  ])('a manual intake %s', async (_, actor, text) => {
    install(() => [entry(ID, '2026-12-08T10:00:00Z', 'intake', actor, null, { intakeKind: 'manual' })])
    renderPage()

    expect(rows(await card())).toEqual([text])
  })

  it('names a channel other than AutoScout24 and the website by its code when a publish there clears «Nicht inserieren»', async () => {
    install(() => [INTAKE, entry('a-1', '2026-12-09T10:00:00Z', 'not_for_listing_cleared', 'u-peter', 'Peter Keller', { channel: 'mobile_de' })])
    renderPage()

    expect(rows(await card())[1]).toBe('09.12.2026«Nicht inserieren» aufgehoben: auf mobile_de publiziert (Peter Keller)')
  })

  it('is the Details tab\'s last block and not on another tab', async () => {
    const user = userEvent.setup()
    install(() => [INTAKE])
    renderPage()

    const region = await card()
    const blocks = [...document.querySelectorAll('section, [role="region"]')]
    expect(blocks[blocks.length - 1]).toBe(region)
    await user.click(screen.getByRole('tab', { name: new RegExp(i18n.t('stockDetail.tabs.wagenbuch')) }))
    await waitFor(() => expect(screen.queryByRole('region', { name: 'Verlauf' })).not.toBeInTheDocument())
  })

  it('shows nothing in present mode', async () => {
    const user = userEvent.setup()
    install(() => [INTAKE])
    renderPage()
    await card()

    await user.click(screen.getByRole('button', { name: i18n.t('common.moreActions') }))
    await user.click(await screen.findByRole('menuitem', { name: i18n.t('stockDetail.present.action') }))

    await screen.findByTestId('stock-present-mode')
    expect(screen.queryByRole('region', { name: 'Verlauf' })).not.toBeInTheDocument()
    expect(screen.queryByText('Aufgenommen von Peter Keller')).not.toBeInTheDocument()
  })

  it('reads the history again after «Nicht inserieren»', async () => {
    const user = userEvent.setup()
    let marked = false
    const backend = install(() => (marked ? [INTAKE, entry('a-9', new Date().toISOString(), 'not_for_listing_marked', 'u-1', 'Mia Muster')] : [INTAKE]))
    renderPage()
    await card()
    const reads = backend.callsTo(/\/history$/, 'GET').length

    marked = true
    await user.click(await screen.findByRole('button', { name: 'Nicht inserieren' }))

    await waitFor(() => expect(backend.callsTo(/\/history$/, 'GET').length).toBeGreaterThan(reads))
    expect(await within(await card()).findByText('«Nicht inserieren» gewählt (Mia Muster)')).toBeInTheDocument()
  })

  // The publish withdraws a «Nicht inserieren» another user chose since this page read the car
  // (the point shows only while this read has none): the clearing is the Verlauf's new entry.
  it('reads the history again after publishing on AutoScout24 (the open point\'s step)', async () => {
    const user = userEvent.setup()
    let published = false
    const cleared = entry('a-9', new Date().toISOString(), 'not_for_listing_cleared', 'u-1', 'Mia Muster', { channel: 'autoscout24' })
    const backend = install(() => (published ? [INTAKE, cleared] : [INTAKE]))
    renderPage()
    await card()
    const reads = backend.callsTo(/\/history$/, 'GET').length

    published = true
    await user.click(await screen.findByRole('button', { name: 'Auf AutoScout24 publizieren' }))

    await waitFor(() => expect(backend.callsTo(/\/publishing\/autoscout24\/publish$/, 'POST')).toHaveLength(1))
    await waitFor(() => expect(backend.callsTo(/\/history$/, 'GET').length).toBeGreaterThan(reads))
    expect(await within(await card()).findByText('«Nicht inserieren» aufgehoben: auf AutoScout24 publiziert (Mia Muster)')).toBeInTheDocument()
  })

  // On the page the website card (Publikation tab) and the Verlauf (Details tab) are never mounted
  // together, and returning to Details reads the history afresh anyway; mounted side by side, only
  // the card's own invalidation re-reads it (a write marks the cache stale without refetching).
  it('reads the history again after publishing on the website (the website card\'s publish)', async () => {
    const user = userEvent.setup()
    let published = false
    const cleared = entry('a-9', new Date().toISOString(), 'not_for_listing_cleared', 'u-1', 'Mia Muster', { channel: 'website' })
    const backend = install(() => (published ? [INTAKE, cleared] : [INTAKE]))
    renderWithProviders(
      <>
        <WebsiteListingCard stockItemId={ID} canPublish />
        <CarHistory stockItemId={ID} locale="de-CH" />
      </>,
    )
    await card()
    const reads = backend.callsTo(/\/history$/, 'GET').length

    published = true
    await user.click(await screen.findByRole('button', { name: 'Auf die Website stellen' }))

    await waitFor(() => expect(backend.callsTo(/\/website-listing\/publish$/, 'POST')).toHaveLength(1))
    await waitFor(() => expect(backend.callsTo(/\/history$/, 'GET').length).toBeGreaterThan(reads))
    expect(await within(await card()).findByText('«Nicht inserieren» aufgehoben: auf der eigenen Website publiziert (Mia Muster)')).toBeInTheDocument()
  })
})

// KAN-1265 PR 8b review: an unpublish and the photo writes are entries of the Verlauf too, so each
// re-reads it (mounted side by side, as above; the page's tabs never show both at once).
describe('CarHistory — read again after the Publikation tab\'s other writes (KAN-1265 PR 8b)', () => {
  const ROW = {
    id: 'pub-1', stockItemId: ID, channel: 'autoscout24', state: 'published', transmissionStatus: 'sent',
    lastPublishedAt: null, lastAttemptedAt: null, lastTransmissionError: null, zusatztitel: null, bemerkungen: null,
    zustandsbeschreibung: null, haendlerbemerkungen: null, youtubeUrl: null, pdfDocumentRef: null, version: 1,
    blockingConditions: [], listingChecks: [],
  }
  const MEDIA = [
    { id: 'm-1', url: 'https://cdn.example.ch/1.jpg', position: 1 },
    { id: 'm-2', url: 'https://cdn.example.ch/2.jpg', position: 2 },
  ]
  const media = new RegExp(`^/inventory/stock-items/${ID}/media`)
  const extra: FakeRoute[] = [
    { method: 'GET', match: new RegExp(`^/inventory/stock-items/${ID}/publishing/autoscout24$`), handler: () => ROW },
    { method: 'POST', match: new RegExp(`^/inventory/stock-items/${ID}/publishing/autoscout24/unpublish$`), handler: () => ({ ...ROW, state: 'not_published' }) },
    {
      method: 'GET',
      match: new RegExp(`^/inventory/stock-items/${ID}/website-listing$`),
      handler: () => ({ stockItemId: ID, isListed: true, listedAt: '2026-12-01T09:00:00Z', unlistedAt: null, version: 2, blockingConditions: [], listingChecks: [] }),
    },
    {
      method: 'POST',
      match: new RegExp(`^/inventory/stock-items/${ID}/website-listing/unpublish$`),
      handler: () => ({ stockItemId: ID, isListed: false, listedAt: null, unlistedAt: new Date().toISOString(), version: 3, blockingConditions: [], listingChecks: [] }),
    },
    { method: 'GET', match: new RegExp(`^/inventory/stock-items/${ID}/media$`), handler: () => MEDIA },
    { method: 'POST', match: new RegExp(`^/inventory/stock-items/${ID}/media$`), handler: () => MEDIA[0] },
    { method: 'DELETE', match: new RegExp(`^/inventory/stock-items/${ID}/media/m-1$`), handler: () => ({}) },
    { method: 'POST', match: new RegExp(`^/inventory/stock-items/${ID}/media/reorder$`), handler: () => MEDIA },
  ]

  it.each([
    ['taking the car off AutoScout24', /\/publishing\/autoscout24\/unpublish$/, async (user: ReturnType<typeof userEvent.setup>) => {
      await user.click(await screen.findByRole('button', { name: 'Von AutoScout24 depublizieren' }))
      await user.click(await screen.findByRole('button', { name: 'Depublizieren' }))
    }],
    ['taking the car off the website', /\/website-listing\/unpublish$/, async (user: ReturnType<typeof userEvent.setup>) => {
      await user.click(await screen.findByRole('button', { name: 'Von der Website nehmen' }))
    }],
    ['adding a photo', media, async (user: ReturnType<typeof userEvent.setup>) => {
      await user.click(await screen.findByRole('button', { name: 'Foto hinzufügen' }))
      await user.type(await screen.findByRole('textbox', { name: /URL des Bildes/ }), 'https://cdn.example.ch/3.jpg')
      await user.click(screen.getByRole('button', { name: 'Hinzufügen' }))
    }],
    ['removing a photo', media, async (user: ReturnType<typeof userEvent.setup>) => {
      await user.click((await screen.findAllByRole('button', { name: 'Entfernen' }))[0])
    }],
    ['reordering the photos', media, async (user: ReturnType<typeof userEvent.setup>) => {
      await user.click((await screen.findAllByRole('button', { name: 'Nach rechts verschieben' }))[0])
    }],
  ])('reads the history again after %s', async (_, written, write) => {
    const user = userEvent.setup()
    const backend = install(() => [INTAKE], extra)
    renderWithProviders(
      <>
        <PublishingTab stockItemId={ID} locale="de-CH" />
        <CarHistory stockItemId={ID} locale="de-CH" />
      </>,
    )
    await card()
    const reads = backend.callsTo(/\/history$/, 'GET').length
    const writes = () => backend.calls.filter((call) => call.method !== 'GET' && written.test(call.pathname)).length

    await write(user)

    await waitFor(() => expect(writes()).toBe(1))
    await waitFor(() => expect(backend.callsTo(/\/history$/, 'GET').length).toBeGreaterThan(reads))
    vi.restoreAllMocks()
  })
})

// KAN-1265 PR 9a-1 (Anto, 24.12.2026): «Bestellung erfassen» in the Verlauf, the delivery as its calendar week.
describe('CarHistory — the order\'s entries (KAN-1265 PR 9a)', () => {
  const ORDER = [
    entry('o-1', '2026-11-03T09:00:00Z', 'order_recorded', 'u-peter', 'Peter Keller', { supplierLabel: 'AMAG Import AG', orderDate: '2026-11-03', expectedDelivery: '2026-12-21' }),
    entry('o-2', '2026-11-04T09:00:00Z', 'order_supplier_changed', 'u-peter', 'Peter Keller', { supplierLabel: 'Emil Frey AG', fromSupplierLabel: 'AMAG Import AG', supplierRemoved: false }),
    entry('o-3', '2026-11-05T09:00:00Z', 'order_date_changed', 'u-peter', 'Peter Keller', { orderDate: '2026-11-04', fromOrderDate: '2026-11-03' }),
    entry('o-4', '2026-11-06T09:00:00Z', 'order_delivery_changed', 'u-peter', 'Peter Keller', { expectedDelivery: '2027-01-25', fromExpectedDelivery: '2026-12-21' }),
  ]

  async function sentences(history: StockItemHistoryEntryRead[], language = 'de'): Promise<(string | undefined)[]> {
    install(() => [INTAKE, ...history])
    await i18n.loadLanguages(language)
    await i18n.changeLanguage(language)
    try {
      renderWithProviders(<CarHistory stockItemId={ID} locale="de-CH" />)
      const texts = (await screen.findByTestId('car-history')).querySelectorAll('li')
      return [...texts].slice(1).map((row) => row.textContent?.slice('dd.mm.yyyy'.length))
    } finally {
      await i18n.changeLanguage('de')
    }
  }

  // «Today» decides whether a week names its year (`calendarWeek`).
  beforeAll(() => {
    vi.useFakeTimers({ toFake: ['Date'] })
    vi.setSystemTime(new Date(2026, 11, 24, 12))
  })
  afterAll(() => vi.useRealTimers())

  it.each([
    ['de', [
      'Bestellung erfasst: bei AMAG Import AG am 03.11.2026, Liefertermin KW 52 (Peter Keller)',
      'Bestellt bei Emil Frey AG statt AMAG Import AG (Peter Keller)',
      'Bestelldatum von 03.11.2026 auf 04.11.2026 korrigiert (Peter Keller)',
      'Liefertermin von KW 52 auf KW 4/2027 verschoben (Peter Keller)',
    ]],
    ['fr', [
      'Commande saisie : chez AMAG Import AG le 03.11.2026, livraison semaine 52 (Peter Keller)',
      'Commandé chez Emil Frey AG (auparavant : AMAG Import AG) (Peter Keller)',
      'Date de commande corrigée du 03.11.2026 au 04.11.2026 (Peter Keller)',
      'Livraison déplacée de la semaine 52 à la semaine 4/2027 (Peter Keller)',
    ]],
    ['it', [
      'Ordine registrato: presso AMAG Import AG il 03.11.2026, consegna settimana 52 (Peter Keller)',
      'Ordinato presso Emil Frey AG (prima: AMAG Import AG) (Peter Keller)',
      'Data d\'ordine corretta dal 03.11.2026 al 04.11.2026 (Peter Keller)',
      'Consegna spostata dalla settimana 52 alla settimana 4/2027 (Peter Keller)',
    ]],
    ['en', [
      'Order recorded: from AMAG Import AG on 03.11.2026, delivery week 52 (Peter Keller)',
      'Ordered from Emil Frey AG instead of AMAG Import AG (Peter Keller)',
      'Order date corrected from 03.11.2026 to 04.11.2026 (Peter Keller)',
      'Delivery moved from week 52 to week 4/2027 (Peter Keller)',
    ]],
  ])('words the order, a new supplier, a corrected date and a moved delivery in %s', async (language, expected) => {
    expect(await sentences(ORDER, language)).toEqual(expected)
  })

  it.each([
    ['de', ['Lieferant geändert statt AMAG Import AG (Peter Keller)', 'Lieferant geändert (Peter Keller)']],
    ['fr', ['Fournisseur modifié (auparavant : AMAG Import AG) (Peter Keller)', 'Fournisseur modifié (Peter Keller)']],
    ['it', ['Fornitore modificato (prima: AMAG Import AG) (Peter Keller)', 'Fornitore modificato (Peter Keller)']],
    ['en', ['Supplier changed (previously: AMAG Import AG) (Peter Keller)', 'Supplier changed (Peter Keller)']],
  ])('words a change to a supplier Contact no longer names in %s', async (language, expected) => {
    expect(
      await sentences(
        [
          entry('o-1', '2026-11-03T09:00:00Z', 'order_supplier_changed', 'u-peter', 'Peter Keller', { fromSupplierLabel: 'AMAG Import AG', supplierRemoved: false }),
          entry('o-2', '2026-11-04T09:00:00Z', 'order_supplier_changed', 'u-peter', 'Peter Keller', { supplierRemoved: false }),
        ],
        language,
      ),
    ).toEqual(expected)
  })

  it('leaves out of the first entry what the order did not give', async () => {
    expect(
      await sentences([
        entry('o-1', '2026-11-03T09:00:00Z', 'order_recorded', 'u-peter', 'Peter Keller', { orderDate: '2026-11-03' }),
        entry('o-2', '2026-11-04T09:00:00Z', 'order_recorded', 'u-peter', 'Peter Keller', { supplierLabel: 'AMAG Import AG', expectedDelivery: '2027-01-25' }),
        entry('o-3', '2026-11-05T09:00:00Z', 'order_recorded', 'u-peter', 'Peter Keller', { supplierLabel: 'AMAG Import AG' }),
        entry('o-4', '2026-11-06T09:00:00Z', 'order_recorded', 'u-peter', 'Peter Keller', { orderDate: '2026-11-03', expectedDelivery: '2026-12-21' }),
      ]),
    ).toEqual([
      'Bestellung erfasst: am 03.11.2026 (Peter Keller)',
      'Bestellung erfasst: bei AMAG Import AG, Liefertermin KW 4/2027 (Peter Keller)',
      'Bestellung erfasst: bei AMAG Import AG (Peter Keller)',
      'Bestellung erfasst: am 03.11.2026, Liefertermin KW 52 (Peter Keller)',
    ])
  })

  it('says a field filled later is set and a cleared one removed — a supplier removed only when the server says so; a name Contact no longer has drops it from the sentence', async () => {
    expect(
      await sentences([
        entry('o-1', '2026-11-03T09:00:00Z', 'order_supplier_changed', 'u-peter', 'Peter Keller', { supplierLabel: 'AMAG Import AG', supplierRemoved: false }),
        entry('o-2', '2026-11-04T09:00:00Z', 'order_date_changed', 'u-peter', 'Peter Keller', { orderDate: '2026-11-03' }),
        entry('o-3', '2026-11-05T09:00:00Z', 'order_delivery_changed', 'u-peter', 'Peter Keller', { expectedDelivery: '2027-02-08' }),
        entry('o-4', '2026-11-06T09:00:00Z', 'order_supplier_changed', 'u-peter', 'Peter Keller', { fromSupplierLabel: 'AMAG Import AG', supplierRemoved: true }),
        entry('o-5', '2026-11-06T09:00:00Z', 'order_date_changed', 'u-peter', 'Peter Keller', { fromOrderDate: '2026-11-03' }),
        entry('o-6', '2026-11-06T09:00:00Z', 'order_delivery_changed', 'u-peter', 'Peter Keller', { fromExpectedDelivery: '2027-02-08' }),
        entry('o-7', '2026-11-07T09:00:00Z', 'order_supplier_changed', null, null, { supplierRemoved: true }),
        // Not cleared, but the new contact is one Contact no longer names: never worded as a removal.
        entry('o-8', '2026-11-08T09:00:00Z', 'order_supplier_changed', 'u-peter', 'Peter Keller', { fromSupplierLabel: 'AMAG Import AG', supplierRemoved: false }),
        entry('o-9', '2026-11-09T09:00:00Z', 'order_supplier_changed', 'u-peter', 'Peter Keller', { supplierRemoved: false }),
      ]),
    ).toEqual([
      'Bestellt bei AMAG Import AG (Peter Keller)',
      'Bestelldatum 03.11.2026 gesetzt (Peter Keller)',
      'Liefertermin KW 6/2027 gesetzt (Peter Keller)',
      'Lieferant AMAG Import AG entfernt (Peter Keller)',
      'Bestelldatum 03.11.2026 entfernt (Peter Keller)',
      'Liefertermin KW 6/2027 entfernt (Peter Keller)',
      'Lieferant entfernt (System)',
      'Lieferant geändert statt AMAG Import AG (Peter Keller)',
      'Lieferant geändert (Peter Keller)',
    ])
  })
})

// KAN-1265 PR 12 (Anto, 25.12.2026, rulings cc, dd): a booking below the km known before, and the take-over
// facts changed later; the condition's text is never shown.
describe('CarHistory — the take-over\'s entries (KAN-1265 PR 12)', () => {
  const TAKE_OVER = [
    entry('t-1', '2026-11-02T09:00:00Z', 'odometer_below_at_purchase', 'u-peter', 'Peter Keller', { odometerKm: 48000, earlierOdometerKm: 50000, earlierOdometerSource: 'valuation' }),
    entry('t-2', '2026-11-02T09:00:00Z', 'odometer_below_at_purchase', 'u-peter', 'Peter Keller', { odometerKm: 48000, earlierOdometerKm: 50000, earlierOdometerSource: 'recorded' }),
    entry('t-3', '2026-11-03T09:00:00Z', 'key_count_changed', 'u-peter', 'Peter Keller', { keyCount: 1, fromKeyCount: 2 }),
    entry('t-4', '2026-11-03T09:00:00Z', 'key_count_changed', 'u-peter', 'Peter Keller', { keyCount: 2 }),
    entry('t-5', '2026-11-04T09:00:00Z', 'tyres_changed', 'u-peter', 'Peter Keller', { tyres: 'summer_and_winter', fromTyres: 'summer_mounted' }),
    entry('t-6', '2026-11-04T09:00:00Z', 'tyres_changed', 'u-peter', 'Peter Keller', { tyres: 'winter_mounted' }),
    entry('t-7', '2026-11-04T09:00:00Z', 'tyres_changed', 'u-peter', 'Peter Keller', { fromTyres: 'winter_mounted' }),
    entry('t-8', '2026-11-05T09:00:00Z', 'take_over_condition_changed', 'u-peter', 'Peter Keller'),
    // KAN-1265 PR 13a (ruling qq): a purchase draft discarded — only who did it.
    entry('t-9', '2026-11-06T09:00:00Z', 'purchase_draft_discarded', 'u-peter', 'Peter Keller'),
  ]

  async function sentences(language: string): Promise<(string | undefined)[]> {
    install(() => [INTAKE, ...TAKE_OVER])
    await i18n.loadLanguages(language)
    await i18n.changeLanguage(language)
    try {
      renderWithProviders(<CarHistory stockItemId={ID} locale="de-CH" />)
      const texts = (await screen.findByTestId('car-history')).querySelectorAll('li')
      return [...texts].slice(1).map((row) => row.textContent?.slice('dd.mm.yyyy'.length))
    } finally {
      await i18n.changeLanguage('de')
    }
  }

  it.each([
    ['de', [
      "Übernommen mit 48'000 km, weniger als bei der Bewertung (50'000 km) (Peter Keller)",
      "Übernommen mit 48'000 km, weniger als zuvor erfasst (50'000 km) (Peter Keller)",
      'Anzahl Schlüssel von 2 auf 1 geändert (Peter Keller)',
      'Anzahl Schlüssel: 2 (Peter Keller)',
      'Reifen dabei von «Sommerreifen montiert» auf «Sommer und Winter» geändert (Peter Keller)',
      'Reifen dabei: Winterreifen montiert (Peter Keller)',
      'Reifen dabei entfernt (Peter Keller)',
      'Zustand bei der Übernahme geändert (Peter Keller)',
      'Einkaufsentwurf verworfen (Peter Keller)',
    ]],
    ['it', [
      "Ripreso a 48'000 km, meno che alla valutazione (50'000 km) (Peter Keller)",
      "Ripreso a 48'000 km, meno di quanto registrato in precedenza (50'000 km) (Peter Keller)",
      'Numero di chiavi cambiato da 2 a 1 (Peter Keller)',
      'Numero di chiavi: 2 (Peter Keller)',
      'Pneumatici forniti cambiati da «Pneumatici estivi montati» a «Estivi e invernali» (Peter Keller)',
      'Pneumatici forniti: Pneumatici invernali montati (Peter Keller)',
      'Pneumatici forniti rimossi (Peter Keller)',
      'Stato alla presa in carico modificato (Peter Keller)',
      "Bozza d'acquisto scartata (Peter Keller)",
    ]],
  ])('words the low km, the keys, the tyres and the condition in %s', async (language, expected) => {
    expect(await sentences(language)).toEqual(expected)
  })
})

// KAN-1694 (FR-I-02b; decided 27.12.2026): a cancelled contract's trade-in that something holds stays in stock: and
// the Verlauf is where a person reads why.
describe('CarHistory — the contract of a trade-in cancelled, the car stays (KAN-1694)', () => {
  const cancelled = (keptBecause: DeleteBlocker[]) =>
    entry('c-1', '2026-12-28T09:00:00Z', 'origin_contract_cancelled', null, null, { contractNumber: 'V-000042', keptBecause })

  async function sentence(language: string, keptBecause: DeleteBlocker[]): Promise<string | undefined> {
    install(() => [INTAKE, cancelled(keptBecause)])
    await i18n.loadLanguages(language)
    await i18n.changeLanguage(language)
    try {
      renderWithProviders(<CarHistory stockItemId={ID} locale="de-CH" />)
      const texts = (await screen.findByTestId('car-history')).querySelectorAll('li')
      return texts[1].textContent?.slice('dd.mm.yyyy'.length)
    } finally {
      await i18n.changeLanguage('de')
    }
  }

  it.each([
    ['de', 'Vertrag V-000042 storniert, Fahrzeug bleibt im Lager: noch inseriert (System)'],
    ['en', 'Contract V-000042 cancelled, vehicle stays in stock: still listed (System)'],
    ['fr', 'Contrat V-000042 annulé, le véhicule reste en stock : encore en ligne (Système)'],
    ['it', 'Contratto V-000042 annullato, il veicolo resta in stock: ancora pubblicato (Sistema)'],
  ])('names the contract and that the car is still listed in %s', async (language, expected) => {
    expect(await sentence(language, ['stock_item_delete_listed'])).toBe(expected)
  })

  it.each<[DeleteBlocker[], string]>([
    [['stock_item_delete_bought'], 'Vertrag V-000042 storniert, Fahrzeug bleibt im Lager: Einkauf ist oder war erfasst (System)'],
    [['stock_item_delete_reserved', 'stock_item_delete_ledger'], 'Vertrag V-000042 storniert, Fahrzeug bleibt im Lager: reserviert, Beträge im Wagenbuch gebucht (System)'],
    [['stock_item_delete_purchase_draft'], 'Vertrag V-000042 storniert, Fahrzeug bleibt im Lager: Einkaufsentwurf vorhanden (System)'],
    // A car that is gone is never said to stay.
    [['stock_item_delete_left_stock', 'stock_item_delete_bought'], 'Vertrag V-000042 storniert: Fahrzeug hat den Bestand verlassen, Einkauf ist oder war erfasst (System)'],
  ])('words every other reason: %s', async (keptBecause, expected) => {
    expect(await sentence('de', keptBecause)).toBe(expected)
  })
})
