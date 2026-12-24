// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, screen, within } from '@testing-library/react'
import i18n from '../../../../i18n'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { installFakeBackend, type FakeRoute } from '../../../../test/fakeBackend'
import { DetailsTab } from './DetailsTab'
import type { StockItemRead } from '../../../../api/types'
import { contact } from '../../../../test/fixtures'

// KAN-1265 PR 9a-2 (Anto, 24.12.2026): a car not yet bought shows its order in «Einkauf · noch offen»
// — «Bestellt bei» (linking to the contact), «Bestellt am», «Liefertermin» as its week, «—» while
// empty — with «Bestellung erfassen» / «Bestellung ändern» for a role that books purchases
// (`stock_acquisition`), never on a trade-in (ruling c). The line «Kostenbasis und Marge gibt es,
// sobald der Einkauf gebucht ist.» is for a reader with prices only (ruling f). A bought car's card is
// as before.

const NOW = '2026-11-01T09:00:00Z'
const ORDERED: StockItemRead = {
  id: 's1', stockNumber: 'S-000314', vehicleLabel: 'VW ID.4 Pro', vin: null, vehicleId: null,
  condition: 'new', conditionChangeTargets: [], lifecycleStatus: 'pipeline', reservationState: 'none', ageingBucket: null,
  odometerKm: null, listPrice: null, effectivePrice: null, basePrice: null, bodyStyle: null,
  exteriorColour: null, firstRegistrationDate: null, inStockAt: null, leftStockAt: null, notForListingAt: null, notForListingBy: null, notForListingByLabel: null, isInvoiceable: false,
  locationId: null, locationLabel: null, notionalInputTaxAmount: null, notionalInputTaxApplicable: null,
  notionalInputTaxOverridden: false, notionalInputTaxRate: null, orderDate: null, expectedDelivery: null,
  orderedFromContactId: null, orderedFromLabel: null,
  pipelineRef: null, purchaseDate: null, purchaseInvoiceRef: null, purchasePrice: null, supplierIsVatRegistered: null,
  supplierContactId: null, supplierLabel: null, valuationRefAmount: null, valuationRefId: null, valuationRefSource: null,
  valuationRefValuedAt: null, configurationId: null, createdAt: NOW, updatedAt: NOW, version: 4,
}
const FILLED: StockItemRead = {
  ...ORDERED, orderedFromContactId: 'c-amag', orderedFromLabel: 'AMAG Import AG', orderDate: '2026-11-03', expectedDelivery: '2027-01-25',
}

const t = (key: string) => i18n.t(key)

// The week is said against today's year («KW 4», «KW 4/2027» outside it).
beforeEach(() => {
  vi.useFakeTimers({ toFake: ['Date'] })
  vi.setSystemTime(new Date('2026-12-24T10:00:00Z'))
})
afterEach(() => vi.useRealTimers())

function renderTab(item: StockItemRead, { canRecordPurchase = true, marginFiguresShown = true, routes = [] as FakeRoute[] } = {}) {
  const backend = installFakeBackend([
    ...routes,
    { method: 'PATCH', match: /^\/inventory\/stock-items\/s1\/order$/, handler: (req) => ({ ...item, ...(req.body as object), version: item.version + 1 }) },
  ])
  renderWithProviders(
    <DetailsTab item={item} locale="de-CH" onSaveField={vi.fn()} onReload={vi.fn()} onRecordPurchase={vi.fn()} canRecordPurchase={canRecordPurchase} marginFiguresShown={marginFiguresShown} />,
  )
  return backend
}

const card = () => screen.getByTestId('order-card')

describe('DetailsTab — the order of a car not yet bought', () => {
  it('shows the three rows as «—» and «Bestellung erfassen» while nothing is known', async () => {
    renderTab(ORDERED)

    expect(await screen.findByText(t('stockDetail.order.title'))).toBeInTheDocument()
    for (const key of ['orderedFrom', 'orderDate', 'expectedDelivery']) {
      expect(within(card()).getByText(t(`stockDetail.order.fields.${key}`))).toBeInTheDocument()
    }
    expect(within(card()).getAllByText('—')).toHaveLength(3)
    expect(within(card()).getByRole('button', { name: t('stockDetail.order.record') })).toBeInTheDocument()
  })

  it('names the supplier as a link, the date and the delivery week, and offers «Bestellung ändern»', async () => {
    const backend = renderTab(FILLED)

    const link = await within(card()).findByRole('link', { name: 'AMAG Import AG' })
    expect(link.getAttribute('href')).toBe('/contacts/c-amag')
    expect(within(card()).getByText('03.11.2026')).toBeInTheDocument()
    expect(within(card()).getByText(i18n.t('stockDetail.order.week', { week: '4/2027' }))).toBeInTheDocument()

    fireEvent.click(within(card()).getByRole('button', { name: t('stockDetail.order.change') }))
    const dialog = await screen.findByRole('dialog', { name: t('stockDetail.order.change') })
    fireEvent.change(within(dialog).getByLabelText((n) => n.startsWith(t('stockDetail.order.fields.orderDate'))), {
      target: { value: '2026-11-04' },
    })
    fireEvent.click(within(dialog).getByRole('button', { name: t('stockDetail.order.submit') }))

    await vi.waitFor(() => expect(backend.calls.filter((c) => c.method === 'PATCH')).toHaveLength(1))
    const patch = backend.calls.find((c) => c.method === 'PATCH')!
    expect(patch.body).toEqual({ orderDate: '2026-11-04' })
    expect(patch.headers.get('If-Match')).toBe('4')
  })

  // Anto, 24.12.2026 (ruling n): the delivery row is named as the Stock list's column in FR/IT/EN; German
  // keeps «Liefertermin». The week reads as the list's: «Week 4» standing alone in English, like «KW 4».
  it('names the delivery row as the Stock list does, and its week the same way, in every language', async () => {
    const expected: Record<string, [string, string]> = {
      de: ['Liefertermin', 'KW 4/2027'],
      fr: ['Livraison prévue', 'semaine 4/2027'],
      it: ['Consegna prevista', 'settimana 4/2027'],
      en: ['Expected delivery', 'Week 4/2027'],
    }
    try {
      for (const [language, [label, week]] of Object.entries(expected)) {
        await i18n.changeLanguage(language)
        renderTab(FILLED)
        expect(await within(card()).findByText(label)).toBeInTheDocument()
        expect(within(card()).getByText(week)).toBeInTheDocument()
        if (language !== 'de') expect(label).toBe(i18n.t('stockList.columns.expectedDelivery'))
        expect(week).toBe(i18n.t('stockList.columns.expectedDeliveryWeek', { week: '4/2027' }))
        cleanup()
      }
    } finally {
      await i18n.changeLanguage('de')
    }
  })

  it('offers no edit to a role that may not book the purchase', async () => {
    renderTab(FILLED, { canRecordPurchase: false })

    await within(card()).findByRole('link', { name: 'AMAG Import AG' })
    expect(within(card()).queryByRole('button', { name: t('stockDetail.order.change') })).toBeNull()
  })

  it('has no order on a trade-in: its purchase is booked as before', async () => {
    renderTab({ ...ORDERED, pipelineRef: 'contract:k-1:trade_in' })
    fireEvent.click(await screen.findByRole('button', { name: t('stockDetail.purchase.title') }))
    expect(await screen.findByText(t('stockDetail.purchase.recordButton'))).toBeInTheDocument()
    expect(screen.queryByTestId('order-card')).toBeNull()
  })

  it('a bought car has no order card', async () => {
    renderTab({ ...FILLED, lifecycleStatus: 'in_stock', purchasePrice: '30000.00', purchaseDate: '2026-11-20', vin: 'WVWZZZE2ZPP000001' })
    fireEvent.click(await screen.findByRole('button', { name: t('stockDetail.purchase.title') }))
    expect(await screen.findByText(t('stockDetail.purchase.fields.purchaseDate'))).toBeInTheDocument()
    expect(screen.queryByTestId('order-card')).toBeNull()
    expect(screen.queryByText(t('stockDetail.order.costLater'))).toBeNull()
  })

  it('says when cost basis and margin come, to a reader with prices', async () => {
    renderTab(ORDERED)
    expect(await within(card()).findByText(t('stockDetail.order.costLater'))).toBeInTheDocument()
  })

  it('keeps the cost-basis line from a reader not shown cost basis and margin («ohne Preise»)', async () => {
    renderTab(ORDERED, { marginFiguresShown: false })
    await within(card()).findByRole('button', { name: t('stockDetail.order.record') })
    expect(screen.queryByText(t('stockDetail.order.costLater'))).toBeNull()
  })

  it.each([
    ['the order\'s supplier', FILLED, 'AMAG Import AG'],
    ['the trade-in\'s contact before the order\'s', { ...FILLED, tradeInContactId: 'c-trade' }, 'Anna Keller'],
  ])('«Einkauf erfassen» preselects %s', async (_, item, name) => {
    renderTab(item, {
      routes: [
        { method: 'GET', match: /^\/contacts\/c-amag$/, handler: () => ({ ...contact({ id: 'c-amag', contactNumber: 'K-1' }), contactType: 'business', companyName: 'AMAG Import AG' }) },
        { method: 'GET', match: /^\/contacts\/c-trade$/, handler: () => contact({ id: 'c-trade', contactNumber: 'K-2', firstName: 'Anna', lastName: 'Keller' }) },
      ],
    })
    fireEvent.click(await screen.findByRole('button', { name: t('stockDetail.purchase.title') }))
    fireEvent.click(await screen.findByRole('button', { name: t('stockDetail.purchase.recordButton') }))

    await vi.waitFor(() => expect(screen.getByTestId('purchase-supplier').textContent).toContain(name))
  })
})
