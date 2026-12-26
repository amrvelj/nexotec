import { describe, expect, it } from 'vitest'
import type { ServiceOrderRead, StayRead } from '../../api/types'
import { TEXT_POSITION, order } from './test/serviceOrderFixtures'
import { dueStep } from './serviceOrderDueStep'

// KAN-1173 (Anto, 2026-12-19, option A): the earliest open step of the road is the filled button.
// KAN-1266 (Anto, 22. and 24.12.2026): none while the work runs, none on a cancelled order except
// «Fahrzeug geht: festhalten» while its car is still here, none once the car left.
// The quality check and «Rechnungsbereit» are one step of the order page: «Abschluss», their own page.

const HERE: StayRead = {
  id: 'stay-1', arrivedAt: '2026-11-27T07:30:00Z', arrivedBy: 'user-1', arrivedByLabel: 'Sandra Keller', arrivalChannel: 'desk',
  arrivalMileage: 63100, previousMileage: 63000, mileageBelowPrevious: false, keyTag: null, parkingPlace: null, remark: null,
  departedAt: null, orders: [],
}
const LEFT: StayRead = { ...HERE, departedAt: '2026-11-27T17:00:00Z' }
const WORK_OPEN = 'service_order_check_work_not_done' as const
const PASSED = 'service_order_check_passed_holds' as const
/** A group the customer stopped: accepted while its hours are billed, else declined (`answers.py`). */
const stoppedJobs = (hoursBilled: boolean): ServiceOrderRead['jobs'] =>
  order().jobs.map((job) => ({ ...job, stopped: true, hoursBilled, answerState: hoursBilled ? 'accepted' : 'declined' }))
const textOnly = (): ServiceOrderRead['jobs'] => order().jobs.map((job) => ({ ...job, positions: [TEXT_POSITION] }))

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

  it('an answer still open wins while the work runs too', () => {
    expect(dueStep(order({ waitingForAnswer: true, stay: HERE, qualityCheckRefusal: WORK_OPEN, workshopStatus: 'in_work' }))).toBe('answer')
  })

  // KAN-1273: a new order's groups are drafts; the server's waitingForAnswer counts waiting ones only.
  it('a group still a draft has no answer yet: «Antwort erfassen», before the car is here', () => {
    const draft = order({ waitingForAnswer: false, stay: null })
    draft.jobs = draft.jobs.map((job) => ({ ...job, answerState: 'draft' as const }))
    expect(dueStep(draft)).toBe('answer')
  })

  it('a stopped draft does not hold the road: the next step leads', () => {
    const base = order({ waitingForAnswer: false, stay: null })
    const stoppedDraft = { ...base.jobs[0], id: 'job-stopped', answerState: 'draft' as const, stopped: true }
    expect(dueStep({ ...base, jobs: [...base.jobs, stoppedDraft] })).toBe('arrival')
  })

  it('a draft added beside an accepted group does not hold the road (the server holds no billing for it)', () => {
    const base = order({ waitingForAnswer: false, stay: HERE, qualityCheckRefusal: PASSED })
    const added = { ...base.jobs[0], id: 'job-added', answerState: 'draft' as const }
    expect(dueStep({ ...base, jobs: [...base.jobs, added] })).toBe('closing')
    expect(dueStep({ ...base, qualityCheckRefusal: null, jobs: [...base.jobs, added] })).toBe('closing')
  })

  it('a draft beside a group stopped «hours billed» (still accepted) does not hold the road either', () => {
    const base = order({ waitingForAnswer: false, stay: HERE, qualityCheckRefusal: PASSED })
    const stoppedAccepted = { ...base.jobs[0], stopped: true }
    const added = { ...base.jobs[0], id: 'job-added', answerState: 'draft' as const, stopped: false }
    expect(dueStep({ ...base, jobs: [stoppedAccepted, added] })).toBe('closing')
  })

  it('every answer in, the car not here: «Fahrzeug ist da»', () => {
    expect(dueStep(order({ waitingForAnswer: false, stay: null }))).toBe('arrival')
  })

  it('a car that came and left was received: no second arrival, the road goes on (KAN-964 take-back)', () => {
    expect(dueStep(order({ waitingForAnswer: false, stay: LEFT, qualityCheckRefusal: PASSED }))).toBe('closing')
  })

  it('the car is here and a check is due (no refusal): «Abschluss», which holds the check', () => {
    expect(dueStep(order({ stay: HERE, qualityCheckRefusal: null }))).toBe('closing')
  })

  it.each([PASSED, 'service_order_check_not_needed'] as const)(
    'the work is done and no check is due (%s): «Abschluss», which ends in «Rechnungsbereit» (KAN-847: never held back)',
    (refusal) => {
      expect(dueStep(order({ stay: HERE, qualityCheckRefusal: refusal }))).toBe('closing')
    },
  )

  it('ready for billing: «Fahrzeug übergeben» (step 13 onwards)', () => {
    expect(dueStep(order({ state: 'ready_for_billing', stay: HERE }))).toBe('handover')
  })
})

describe('dueStep: no button (KAN-1266)', () => {
  it.each(['car_here', 'in_work'] as const)('none while the work runs (%s)', (workshopStatus) => {
    expect(dueStep(order({ stay: HERE, qualityCheckRefusal: WORK_OPEN, workshopStatus }))).toBeNull()
  })

  it('none while a failed check sends the car back to work', () => {
    expect(dueStep(order({ stay: HERE, qualityCheckRefusal: WORK_OPEN, qualityCheckFailed: true, workshopStatus: 'in_work' }))).toBeNull()
  })

  it('an order without labour has no work that runs: the road goes on to «Abschluss»', () => {
    expect(dueStep(order({ stay: HERE, qualityCheckRefusal: WORK_OPEN, workshopStatus: 'car_here', jobs: textOnly() }))).toBe('closing')
  })

  // As the server sends it (`answerable_order_ids`): with its only group stopped, none can take an answer.
  it('the only group stopped with its hours billed: only «Abschluss» is left, no new group', () => {
    const stopped = order({ stay: HERE, qualityCheckRefusal: WORK_OPEN, workshopStatus: 'car_here', jobs: stoppedJobs(true) })
    expect(stopped.hasAnswerableJob).toBe(false)
    expect(dueStep(stopped)).toBe('closing')
  })

  it('the only group stopped and nothing billed: «Gruppe hinzufügen»', () => {
    expect(dueStep(order({ stay: HERE, qualityCheckRefusal: WORK_OPEN, workshopStatus: 'car_here', jobs: stoppedJobs(false) }))).toBe('addJob')
  })

  it('a clock that runs is work, whatever the positions say', () => {
    expect(dueStep(order({ stay: HERE, qualityCheckRefusal: WORK_OPEN, workshopStatus: 'in_work', jobs: textOnly() }))).toBeNull()
  })

  it('a cancelled order has none', () => {
    expect(dueStep(order({ state: 'cancelled', jobs: [] }))).toBeNull()
    expect(dueStep(order({ state: 'cancelled', waitingForAnswer: true }))).toBeNull()
  })

  it('a cancelled order whose car is still here: «Fahrzeug geht: festhalten»', () => {
    expect(dueStep(order({ state: 'cancelled', stay: HERE, carStillHere: true }))).toBe('carLeaves')
  })

  it('KAN-1333: the car handed over: the road has ended, no step is due', () => {
    expect(dueStep(order({ state: 'ready_for_billing', stay: LEFT, workshopStatus: 'handed_over' }))).toBeNull()
  })
})
