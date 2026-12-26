import { describe, expect, it } from 'vitest'
import type { StayRead } from '../../api/types'
import { LABOUR_BY_TIME, order } from './test/serviceOrderFixtures'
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
    const base = order({ waitingForAnswer: false, stay: HERE, qualityCheckRefusal: 'service_order_check_passed_holds' })
    const added = { ...base.jobs[0], id: 'job-added', answerState: 'draft' as const }
    expect(dueStep({ ...base, jobs: [...base.jobs, added] })).toBe('readyForBilling')
    expect(dueStep({ ...base, qualityCheckRefusal: null, jobs: [...base.jobs, added] })).toBe('qualityCheck')
  })

  it('a draft beside a group stopped «hours billed» (still accepted) does not hold the road either', () => {
    const base = order({ waitingForAnswer: false, stay: HERE, qualityCheckRefusal: 'service_order_check_passed_holds' })
    const stoppedAccepted = { ...base.jobs[0], stopped: true }
    const added = { ...base.jobs[0], id: 'job-added', answerState: 'draft' as const, stopped: false }
    expect(dueStep({ ...base, jobs: [stoppedAccepted, added] })).toBe('readyForBilling')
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

  // KAN-1258 (Anto, option A): while the work runs and a position needs the check, «Qualitätskontrolle»
  // leads (disabled by the page); a text-only order or one with no check needed reads work_not_done too.
  describe('the work still runs (KAN-1258)', () => {
    const withCheck = (checkNeeded: boolean) =>
      order().jobs.map((job) => ({ ...job, positions: job.positions.map((p) => (p.id === LABOUR_BY_TIME.id ? { ...p, checkNeeded } : p)) }))

    it('a position needs the check: «Qualitätskontrolle»', () => {
      expect(dueStep(order({ stay: HERE, qualityCheckRefusal: 'service_order_check_work_not_done', jobs: withCheck(true) }))).toBe(
        'qualityCheck',
      )
    })

    it('no position needs the check: «Rechnungsbereit»', () => {
      expect(dueStep(order({ stay: HERE, qualityCheckRefusal: 'service_order_check_work_not_done', jobs: withCheck(false) }))).toBe(
        'readyForBilling',
      )
    })

    it('the check is on a stopped group only: «Rechnungsbereit» (its labour no longer counts)', () => {
      const jobs = withCheck(true).map((job) => ({ ...job, stopped: true }))
      expect(
        dueStep(order({ stay: HERE, qualityCheckRefusal: 'service_order_check_work_not_done', jobs, hasAnswerableJob: true })),
      ).toBe('readyForBilling')
    })

    it('a passed check that holds is not due again, a position needing it or not', () => {
      expect(dueStep(order({ stay: HERE, qualityCheckRefusal: 'service_order_check_passed_holds', jobs: withCheck(true) }))).toBe(
        'readyForBilling',
      )
    })
  })

  it('ready for billing: «Fahrzeug übergeben» (step 13 onwards)', () => {
    expect(dueStep(order({ state: 'ready_for_billing', stay: HERE }))).toBe('handover')
  })

  it('KAN-1333: the car handed over: the road has ended, no step is due', () => {
    expect(dueStep(order({ state: 'ready_for_billing', stay: LEFT, workshopStatus: 'handed_over' }))).toBeNull()
  })

  it('a cancelled order keeps «Antwort erfassen» (disabled by the page)', () => {
    expect(dueStep(order({ state: 'cancelled', jobs: [] }))).toBe('answer')
  })
})
