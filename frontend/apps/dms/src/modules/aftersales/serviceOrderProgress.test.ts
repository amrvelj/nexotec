import { describe, expect, it } from 'vitest'
import type { ServiceOrderRead, StayRead } from '../../api/types'
import { order, plannedOnTwoPeople, planning } from './test/serviceOrderFixtures'
import { orderProgress, type ProgressStepId } from './serviceOrderProgress'

// KAN-1266 (ADR-380 (9); Anto, 22. and 23.12.2026): the seven steps of the progress line. ✓ means
// reached; the first step not reached is the current one; each step shows its own truth.

const HERE: StayRead = {
  id: 'stay-1', arrivedAt: '2026-11-27T07:30:00Z', arrivedBy: 'user-1', arrivedByLabel: 'Sandra Keller', arrivalChannel: 'desk',
  arrivalMileage: 63100, previousMileage: 63000, mileageBelowPrevious: false, keyTag: null, parkingPlace: null, remark: null,
  departedAt: null, orders: [],
}
const LEFT: StayRead = { ...HERE, departedAt: '2026-11-27T17:00:00Z', departureKind: 'handover' }

const WORK_OPEN = 'service_order_check_work_not_done' as const
const waiting = (base: ServiceOrderRead): ServiceOrderRead => ({
  ...base, waitingForAnswer: true, jobs: base.jobs.map((job) => ({ ...job, answerState: 'waiting' as const })),
})
const reached = (read: ServiceOrderRead) => orderProgress(read).steps.filter((step) => step.state === 'done').map((step) => step.id)
const current = (read: ServiceOrderRead): ProgressStepId | undefined =>
  orderProgress(read).steps.find((step) => step.state === 'current')?.id

describe('orderProgress (KAN-1266)', () => {
  it('has the seven steps in the drawn order', () => {
    expect(orderProgress(order()).steps.map((step) => step.id)).toEqual(['promised', 'planned', 'arrived', 'work', 'checked', 'ready', 'handedOver'])
  })

  it('a new order whose groups wait for the answer: nothing reached, «Zugesagt» is current', () => {
    const read = waiting(order({ qualityCheckRefusal: WORK_OPEN }))
    expect(reached(read)).toEqual([])
    expect(current(read)).toBe('promised')
  })

  it('«Zugesagt» is reached with the first accepted group, though another still waits', () => {
    const base = order({ qualityCheckRefusal: WORK_OPEN, waitingForAnswer: true })
    const read = { ...base, jobs: [...base.jobs, { ...base.jobs[0], id: 'job-2', answerState: 'waiting' as const }] }
    expect(reached(read)).toEqual(['promised'])
    expect(current(read)).toBe('planned')
  })

  it('«Eingeplant» is reached with the first booking of work, and not by one that was released', () => {
    const planned = plannedOnTwoPeople()
    const read = order({ qualityCheckRefusal: WORK_OPEN, planning: planned })
    expect(reached(read)).toEqual(['promised', 'planned'])
    expect(current(read)).toBe('arrived')
    const released = planning({ jobs: planned.jobs.map((job) => ({ ...job, bookings: job.bookings.map((b) => ({ ...b, status: 'released' as const })) })) })
    expect(reached(order({ qualityCheckRefusal: WORK_OPEN, planning: released }))).toEqual(['promised'])
  })

  it('a booked «Annahme» counts as «Eingeplant»; its time without a booking, or an «Abholung» alone, does not', () => {
    const slot = { at: '2026-12-01T06:30:00Z', bookingId: 'slot-1', reserved: true, resources: [] }
    const withPlan = (overrides: Parameters<typeof planning>[0]) => order({ qualityCheckRefusal: WORK_OPEN, planning: planning(overrides) })
    expect(reached(withPlan({ dropOff: slot }))).toEqual(['promised', 'planned'])
    expect(reached(withPlan({ dropOff: { ...slot, reserved: false } }))).toEqual(['promised'])
    expect(reached(withPlan({ pickUp: slot }))).toEqual(['promised'])
  })

  it('each step shows its own truth: the car is here though nobody accepted and nothing is planned', () => {
    const read = waiting(order({ qualityCheckRefusal: WORK_OPEN, stay: HERE, workshopStatus: 'car_here' }))
    expect(reached(read)).toEqual(['arrived'])
    expect(current(read)).toBe('promised')
  })

  it('while the work runs «In Arbeit» is the current step', () => {
    const read = order({ qualityCheckRefusal: WORK_OPEN, planning: plannedOnTwoPeople(), stay: HERE, workshopStatus: 'in_work' })
    expect(reached(read)).toEqual(['promised', 'planned', 'arrived'])
    expect(current(read)).toBe('work')
  })

  it('a failed quality check stays on «In Arbeit»', () => {
    const read = order({ qualityCheckRefusal: WORK_OPEN, qualityCheckFailed: true, planning: plannedOnTwoPeople(), stay: HERE, workshopStatus: 'in_work' })
    expect(current(read)).toBe('work')
  })

  it('the work is done and a check is due: «Kontrolliert» is current', () => {
    const read = order({ qualityCheckRefusal: null, planning: plannedOnTwoPeople(), stay: HERE, workshopStatus: 'work_done' })
    expect(reached(read)).toEqual(['promised', 'planned', 'arrived', 'work'])
    expect(current(read)).toBe('checked')
  })

  it.each(['service_order_check_passed_holds', 'service_order_check_not_needed'] as const)(
    '«Kontrolliert» is reached once the check passed, or the work is done and no position needs one (%s)',
    (refusal) => {
      const read = order({ qualityCheckRefusal: refusal, planning: plannedOnTwoPeople(), stay: HERE, workshopStatus: 'checked' })
      expect(reached(read)).toEqual(['promised', 'planned', 'arrived', 'work', 'checked'])
      expect(current(read)).toBe('ready')
    },
  )

  it('ready for billing: the work and the check were proven by the server\'s stops, also on an order without labour', () => {
    const read = order({ state: 'ready_for_billing', qualityCheckRefusal: 'service_order_frozen', stay: HERE, workshopStatus: 'car_here' })
    expect(reached(read)).toEqual(['promised', 'arrived', 'work', 'checked', 'ready'])
    // Never planned, and it says so: the first step not reached is the current one.
    expect(current(read)).toBe('planned')
  })

  it('a handed-over order shows all seven reached, planned or not, and no current step', () => {
    const read = order({ state: 'ready_for_billing', qualityCheckRefusal: 'service_order_frozen', stay: LEFT, workshopStatus: 'handed_over' })
    expect(reached(read)).toHaveLength(7)
    expect(current(read)).toBeUndefined()
    expect(orderProgress(read).ended).toBeNull()
  })

  it('taken back from «Rechnungsbereit» after the handover: the car did leave, «Rechnungsbereit» is open again', () => {
    const read = order({ qualityCheckRefusal: 'service_order_check_passed_holds', planning: plannedOnTwoPeople(), stay: LEFT, workshopStatus: 'handed_over' })
    expect(reached(read)).toEqual(['promised', 'planned', 'arrived', 'work', 'checked', 'handedOver'])
    expect(current(read)).toBe('ready')
  })

  it('a cancelled order has no current step; its car that only left was not handed over', () => {
    const left: StayRead = { ...HERE, departedAt: '2026-11-27T17:00:00Z', departureKind: 'cancelled_order' }
    const read = order({ state: 'cancelled', qualityCheckRefusal: 'service_order_frozen', stay: left, workshopStatus: 'handed_over' })
    const progress = orderProgress(read)
    expect(progress.ended).toBe('cancelled')
    expect(current(read)).toBeUndefined()
    expect(reached(read)).toEqual(['promised', 'arrived'])
  })

  it('a no-show has no current step either', () => {
    const noShow = { id: 'n-1', missedDropOffAt: '2026-12-01T06:30:00Z', markedAt: '2026-12-01T09:00:00Z', markedBy: 'user-1', markedByLabel: 'Sandra Keller', endedAt: null, endedReason: null }
    const read = order({ qualityCheckRefusal: WORK_OPEN, planning: planning({ noShow }) })
    expect(orderProgress(read).ended).toBe('noShow')
    expect(current(read)).toBeUndefined()
    expect(reached(read)).toEqual(['promised'])
  })
})
