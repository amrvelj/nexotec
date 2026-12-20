import { describe, expect, it } from 'vitest'
import type { StayRead } from '../../api/types'
import { order } from './test/serviceOrderFixtures'
import { dueStep } from './serviceOrderDueStep'

// KAN-1173 (Anto, 2026-12-19, option A): the earliest open step of the road is the filled button.

const HERE: StayRead = {
  id: 'stay-1', arrivedAt: '2026-11-27T07:30:00Z', arrivedBy: 'user-1', arrivedByLabel: 'Sandra Keller', arrivalChannel: 'desk',
  arrivalMileage: 63100, previousMileage: 63000, mileageBelowPrevious: false, keyTag: null, parkingPlace: null, remark: null,
  departedAt: null, orders: [],
}
const LEFT: StayRead = { ...HERE, departedAt: '2026-11-27T17:00:00Z' }

describe('dueStep (KAN-1173)', () => {
  it('an open order without a group that can take an answer: «Gruppe hinzufügen» (KAN-950)', () => {
    expect(dueStep(order({ jobs: [] }))).toBe('addJob')
  })

  it('a group waits for the answer: «Antwort erfassen», before the car is here', () => {
    expect(dueStep(order({ waitingForAnswer: true }))).toBe('answer')
  })

  it('an answer still open wins over a due check (step 05 / 11 of «Ein Werkstatttag»)', () => {
    expect(dueStep(order({ waitingForAnswer: true, stay: HERE, qualityCheckRefusal: null }))).toBe('answer')
  })

  it('every answer in, the car not here: «Fahrzeug ist da»', () => {
    expect(dueStep(order({ waitingForAnswer: false, stay: null }))).toBe('arrival')
  })

  it('a car that came and left was received: no second arrival, the road goes on (KAN-964 take-back)', () => {
    expect(dueStep(order({ waitingForAnswer: false, stay: LEFT, qualityCheckRefusal: 'service_order_check_passed_holds' }))).toBe(
      'readyForBilling',
    )
  })

  it('the car is here and a check is due (no refusal): «Qualitätskontrolle»', () => {
    expect(dueStep(order({ stay: HERE, qualityCheckRefusal: null }))).toBe('qualityCheck')
  })

  it.each(['service_order_check_passed_holds', 'service_order_check_not_needed', 'service_order_check_work_not_done'] as const)(
    'the car is here and no check is due (%s): «Rechnungsbereit» (KAN-847: never held back)',
    (refusal) => {
      expect(dueStep(order({ stay: HERE, qualityCheckRefusal: refusal }))).toBe('readyForBilling')
    },
  )

  it('ready for billing: «Fahrzeug übergeben» (step 13 onwards)', () => {
    expect(dueStep(order({ state: 'ready_for_billing', stay: HERE }))).toBe('handover')
  })

  it('a cancelled order keeps «Antwort erfassen» (disabled by the page)', () => {
    expect(dueStep(order({ state: 'cancelled', jobs: [] }))).toBe('answer')
  })
})
