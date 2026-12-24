// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { screen } from '@testing-library/react'
import i18n from '../../../../i18n'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { installFakeBackend } from '../../../../test/fakeBackend'
import { CarOpenPoints } from './CarOpenPoints'
import type { PublishingRead, StockItemRead } from '../../../../api/types'

// KAN-1265 PR 9a-2 (the board): «Nicht eingekauft» on an ordered car says what is known of the order —
// «Bestellt bei AMAG Import AG am 03.11.2026, Liefertermin KW 4. Wenn der Wagen kommt: Konfiguration
// prüfen, VIN und Einkauf erfassen.» — only the parts known; a car with no order keeps today's line.

const NOW = '2026-11-01T09:00:00Z'
const CAR = {
  id: 's1', stockNumber: 'S-000314', vehicleLabel: 'VW ID.4 Pro', vin: null, vehicleId: null, condition: 'new',
  conditionChangeTargets: [], lifecycleStatus: 'pipeline', reservationState: 'none', odometerKm: null, listPrice: null,
  effectivePrice: '52900.00', purchasePrice: null, purchaseDate: null, leftStockAt: null, notForListingAt: null,
  pipelineRef: null, tradeInVin: null, orderedFromContactId: null, orderedFromLabel: null, orderDate: null, expectedDelivery: null,
  createdAt: NOW, updatedAt: NOW, version: 2,
} as unknown as StockItemRead

const LISTING = {
  id: 'pub-1', stockItemId: 's1', channel: 'autoscout24', state: 'published', transmissionStatus: 'transmitted',
  lastPublishedAt: NOW, lastAttemptedAt: NOW, lastTransmissionError: null, blockingConditions: [], listingChecks: [], version: 1,
} as unknown as PublishingRead

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['Date'] })
  vi.setSystemTime(new Date('2026-12-24T10:00:00Z'))
})
afterEach(() => vi.useRealTimers())

function renderPoints(item: StockItemRead) {
  installFakeBackend([
    { method: 'GET', match: /^\/inventory\/stock-items\/s1\/media$/, handler: () => [{ id: 'm-1', url: 'https://cdn.example.ch/1.jpg', position: 1 }] },
    { method: 'GET', match: /^\/inventory\/stock-items\/s1\/publishing\/autoscout24$/, handler: () => LISTING },
  ])
  renderWithProviders(<CarOpenPoints item={item} locale="de-CH" canPublish={false} onReload={() => {}} />)
}

const K = 'stockDetail.openPoints.notBought.ordered'
const line = (facts: string) => i18n.t(`${K}.line`, { facts })

describe('CarOpenPoints — the order on «Nicht eingekauft»', () => {
  it('says the whole order, the week included', async () => {
    renderPoints({ ...CAR, orderedFromContactId: 'c-amag', orderedFromLabel: 'AMAG Import AG', orderDate: '2026-11-03', expectedDelivery: '2026-01-19' })

    expect(
      await screen.findByText(
        'Bestellt bei AMAG Import AG am 03.11.2026, Liefertermin KW 4. Wenn der Wagen kommt: Konfiguration prüfen, VIN und Einkauf erfassen.',
      ),
    ).toBeInTheDocument()
  })

  // Anto, 24.12.2026 (ruling o): what is not known is left out — every shape short of the whole order.
  it.each([
    ['the supplier alone', { orderedFromContactId: 'c-amag', orderedFromLabel: 'AMAG Import AG' }, i18n.t(`${K}.supplier`, { supplier: 'AMAG Import AG' })],
    ['the date alone', { orderDate: '2026-11-03' }, i18n.t(`${K}.onDate`, { date: '03.11.2026' })],
    [
      'the supplier and the date',
      { orderedFromContactId: 'c-amag', orderedFromLabel: 'AMAG Import AG', orderDate: '2026-11-03' },
      i18n.t(`${K}.supplierOnDate`, { supplier: 'AMAG Import AG', date: '03.11.2026' }),
    ],
    [
      'the date and the delivery',
      { orderDate: '2026-11-03', expectedDelivery: '2026-01-19' },
      i18n.t(`${K}.withDelivery`, { ordered: i18n.t(`${K}.onDate`, { date: '03.11.2026' }), week: '4' }),
    ],
    ['the delivery alone', { expectedDelivery: '2027-01-25' }, i18n.t(`${K}.delivery`, { week: '4/2027' })],
    [
      'the supplier and the delivery',
      { orderedFromContactId: 'c-amag', orderedFromLabel: 'AMAG Import AG', expectedDelivery: '2026-01-19' },
      i18n.t(`${K}.withDelivery`, { ordered: i18n.t(`${K}.supplier`, { supplier: 'AMAG Import AG' }), week: '4' }),
    ],
  ])('says only what is known: %s', async (_, order, facts) => {
    renderPoints({ ...CAR, ...order })

    expect(await screen.findByText(line(facts))).toBeInTheDocument()
  })

  it('keeps the line of a car with no order', async () => {
    renderPoints({ ...CAR, condition: 'used' })

    expect(await screen.findByText(i18n.t('stockDetail.openPoints.notBought.takenIn', { date: '01.11.2026' }))).toBeInTheDocument()
    expect(screen.queryByText(/Wenn der Wagen kommt/)).toBeNull()
  })
})
