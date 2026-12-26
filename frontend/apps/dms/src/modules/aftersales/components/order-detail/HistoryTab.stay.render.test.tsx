// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { screen } from '@testing-library/react'
import i18n from '../../../../i18n'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { installFakeBackend } from '../../../../test/fakeBackend'
import { ORDER_ID } from '../../test/serviceOrderFixtures'
import { HistoryTab } from './HistoryTab'

// KAN-1333 (full check of staging, 22.12.2026): «Fahrzeug übergeben» in «Verlauf» said nothing more —
// not who collected the car, not the mileage, not the key. The audit rows carry these facts
// (`departure.py`, `stays.py`, `clock_corrections.py`); the entries show them.

const entry = (action: string, after: Record<string, unknown> | null, before: Record<string, unknown> | null = null) => ({
  id: 'h-1', action, actorId: 'user-1', actorLabel: 'Sandra Keller', before, after, reason: null, createdAt: '2026-12-22T15:00:00Z',
})

async function renderEntry(...given: Parameters<typeof entry>) {
  installFakeBackend([{ method: 'GET', match: /\/history$/, handler: () => ({ items: [entry(...given)] }) }])
  renderWithProviders(<HistoryTab orderId={ORDER_ID} version={1} />)
  return screen.findByTestId('history-entry')
}

const HANDED_OVER = {
  stayId: 'stay-1', kind: 'handover', departedAt: '2026-12-22T15:00:00+00:00', orders: [],
  takenBy: { kind: 'contact', contactId: 'contact-1', name: 'Nicola Croci' },
  keyHandedOver: true, keyTag: 'Schlüssel 03', mileage: 63100, previousMileage: 63160, creditBlock: true, paymentReceived: true,
  payment: { amount: '1553.35', method: 'card', takenByLabel: 'Sandra Keller', takenAt: '2026-12-22T15:00:00+00:00' },
}

afterEach(async () => {
  await i18n.changeLanguage('de')
})

describe('D3 «Verlauf»: the car arrived and left (KAN-1333)', () => {
  it('«Fahrzeug übergeben» says who collected the car, the mileage, the key and the payment', async () => {
    const row = await renderEntry('service_order_handed_over', HANDED_OVER)
    expect(row).toHaveTextContent('Abgeholt von: Nicola Croci · Auftraggeber')
    expect(row).toHaveTextContent("Kilometerstand: 63'100 km, tiefer als der letzte Stand (63'160 km)")
    expect(row).toHaveTextContent('Schlüssel übergeben (Schlüssel 03)')
    expect(row).toHaveTextContent("Zahlung erhalten: CHF 1'553.35 · Karte")
    expect(row).not.toHaveTextContent('contact-1')
  })

  it('a handover without a tag, a payment or a lower mileage says only what is recorded', async () => {
    const row = await renderEntry('service_order_handed_over', {
      ...HANDED_OVER, takenBy: { kind: 'other', contactId: null, name: 'Lisa Fahrer' }, keyTag: null, previousMileage: 63000,
      creditBlock: false, paymentReceived: null, payment: null,
    })
    expect(row).toHaveTextContent('Abgeholt von: Lisa Fahrer · Andere Person')
    expect(row).toHaveTextContent('Schlüssel übergeben')
    expect(row).not.toHaveTextContent('Schlüssel übergeben (')
    expect(row).not.toHaveTextContent('tiefer als')
    expect(row).not.toHaveTextContent('Zahlung')
  })

  it('a payment ticked before its amount was asked reads «Betrag nicht bekannt»', async () => {
    const row = await renderEntry('service_order_handed_over', { ...HANDED_OVER, payment: undefined })
    expect(row).toHaveTextContent('Zahlung erhalten: Als Häkchen erfasst, Betrag nicht bekannt')
  })

  it('«Fahrzeug ist da» says the mileage, the key tag, the parking place and the remark', async () => {
    const row = await renderEntry('service_order_car_arrived', {
      stayId: 'stay-1', mileage: 42180, previousMileage: 41000, keyTag: '12', parkingPlace: 'P4', remark: 'Kratzer hinten links', channel: 'desk',
    })
    expect(row).toHaveTextContent("Kilometerstand: 42'180 km")
    expect(row).toHaveTextContent('Schlüsselanhänger: 12')
    expect(row).toHaveTextContent('Parkplatz: P4')
    expect(row).toHaveTextContent('Bemerkung: Kratzer hinten links')
  })

  it('an arrival without a tag, place or remark shows the mileage alone, flagged when lower', async () => {
    const row = await renderEntry('service_order_car_arrived', {
      stayId: 'stay-1', mileage: 42180, previousMileage: 43000, keyTag: null, parkingPlace: null, remark: null, channel: 'desk',
    })
    expect(row).toHaveTextContent("Kilometerstand: 42'180 km, tiefer als der letzte Stand (43'000 km)")
    for (const label of ['Schlüsselanhänger', 'Parkplatz', 'Bemerkung']) expect(row).not.toHaveTextContent(label)
  })

  it('«Fahrzeug gegangen (festgehalten)» says when the car left and who took it', async () => {
    const row = await renderEntry('service_order_car_left', {
      stayId: 'stay-1', kind: 'cancelled_order', departedAt: '2026-12-21T09:30:00+00:00', orders: [],
      takenBy: { kind: 'other', contactId: null, name: 'Lisa Fahrer' },
    })
    expect(row).toHaveTextContent('Gegangen: 21.12.2026 10:30')
    expect(row).toHaveTextContent('Abgeholt von: Lisa Fahrer')
    expect(row).not.toHaveTextContent('Andere Person')
  })

  it('«Zahlung korrigiert» says the amount and how it was paid, before → after', async () => {
    const row = await renderEntry(
      'service_stay_payment_corrected',
      { stayId: 'stay-1', paymentId: 'p2', correctsPaymentId: 'p1', amount: '129.25', method: 'card', takenByLabel: 'Sandra Keller', takenAt: '2026-12-22T15:00:00+00:00' },
      { paymentId: 'p1', amount: '120.00', method: 'cash' },
    )
    expect(row).toHaveTextContent('Bezahlter Betrag: CHF 120.00 · Bar → CHF 129.25 · Karte')
  })

  it('«Zeit nachgetragen» says for whom, from when to when, and why', async () => {
    const row = await renderEntry('service_order_clock_added', {
      clockId: 'c', person: 'Marco Mechaniker', positionId: 'p', startedAt: '2026-12-22T08:00:00Z', stoppedAt: '2026-12-22T09:30:00Z',
      reason: 'Hat vergessen zu stempeln', timeToBillReopened: null,
    })
    expect(row).toHaveTextContent('Marco Mechaniker: 22.12.2026 09:00–10:30')
    expect(row).toHaveTextContent('Grund: Hat vergessen zu stempeln')
  })

  it('an entry without its facts (written before they were kept) shows its headline alone', async () => {
    const row = await renderEntry('service_order_handed_over', { stayId: 'stay-1' })
    expect(row).toHaveTextContent(i18n.t('serviceOrder.history.actions.service_order_handed_over'))
    expect(row.textContent).not.toContain('—')
    expect(row).not.toHaveTextContent('Abgeholt von')
  })

  it.each(['fr', 'it', 'en'] as const)('names the facts in %s', async (language) => {
    await i18n.changeLanguage(language)
    const row = await renderEntry('service_order_handed_over', HANDED_OVER)
    expect(row).toHaveTextContent(i18n.t('serviceOrder.departure.takenBy'))
    expect(row).toHaveTextContent(i18n.t('serviceOrder.departure.takerKind.contact'))
    expect(row).toHaveTextContent(i18n.t('serviceOrder.payment.methods.card'))
    expect(row).not.toHaveTextContent('Abgeholt')
    expect(row.textContent).not.toMatch(/serviceOrder\.|\{\{/)
  })
})
