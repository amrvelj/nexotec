import { describe, expect, it } from 'vitest'
import '../../../../test/texts'
import i18n from '../../../../i18n'
import type { BillingRead } from '../../../../api/types'
import { order } from '../../test/serviceOrderFixtures'
import { openPoints, orderStops } from './openPoints'

// KAN-1266: the words of «Abschluss»'s bar are the server's one review (KAN-816) plus what the page
// holds unsaved; they hold no rule of their own.

const t = (key: string, options?: Record<string, unknown>) => i18n.t(key, options)
const NONE = { typed: new Set<string>(), check: false }
const stop = (reason: string) => ({ reason: `service_order_billing_${reason}`, message: 'x', jobIds: [], positionIds: [] })
const time = (positionId: string, chosen: BillingRead['times'][number]['chosen'] = null): BillingRead['times'][number] => ({
  positionId, jobId: 'job-1', jobName: 'Service', jobAdditionNumber: null, text: 'Bremsen', done: true, timeUnit: 'hours',
  offeredMinutes: '90.00', countedMinutes: '37.00', countedBeforeFailMinutes: null, proposalCountedMinutes: '45.00',
  proposalCountedBeforeFailMinutes: null, chosen,
})
const CHOSEN = { choice: 'offered' as const, minutes: '90.00', chosenAt: '2026-12-01T10:00:00Z', chosenBy: 'user-1' }
const billing = (overrides: Partial<BillingRead> = {}): BillingRead => ({
  orderId: 'order-1', version: 1, readyForBilling: false, stops: [], warnings: [], times: [], stepMinutes: 15, totals: null, costCeiling: null,
  paymentTerms: { code: null, days: 30, source: 'dealership_default', locked: false, contactCode: null, orderCode: null },
  package: null, packageVersions: [], ...overrides,
})
const words = (...args: Parameters<typeof openPoints> extends [unknown, ...infer Rest] ? Rest : never) => openPoints(t, ...args).map((p) => p.words)

describe('openPoints (KAN-1266)', () => {
  it('nothing open: no words', () => {
    expect(openPoints(t, order(), billing({ times: [time('p-1', CHOSEN)] }), NONE)).toEqual([])
  })

  it('names what only the order can settle first, then the times, then the check', () => {
    const read = billing({ stops: [stop('vin_missing'), stop('check_open'), stop('time_not_chosen')], times: [time('p-1'), time('p-2', CHOSEN)] })
    expect(openPoints(t, order({ qualityCheckRefusal: null }), read, NONE)).toEqual([
      { part: 'order', words: 'VIN eintragen' },
      { part: 'times', words: 'Zeit zu verrechnen bei einer Arbeit' },
      { part: 'check', words: 'Qualitätskontrolle' },
    ])
    expect(orderStops(read).map((s) => s.reason)).toEqual(['service_order_billing_vin_missing'])
  })

  it('counts the times still open, one being typed over a chosen one included', () => {
    const read = billing({ stops: [stop('time_not_chosen')], times: [time('p-1'), time('p-2'), time('p-3', CHOSEN)] })
    expect(words(order(), read, NONE)).toEqual(['Zeit zu verrechnen bei 2 Arbeiten'])
    expect(words(order(), read, { typed: new Set(['p-3']), check: false })).toEqual(['Zeit zu verrechnen bei 3 Arbeiten'])
  })

  it('a check picked but not saved, and one that did not pass, say so', () => {
    const read = billing({ stops: [stop('check_open')] })
    expect(words(order({ qualityCheckRefusal: null }), read, { typed: new Set(), check: true })).toEqual(['Kontrolle speichern'])
    expect(words(order({ qualityCheckRefusal: 'service_order_check_work_not_done', qualityCheckFailed: true }), read, NONE)).toEqual([
      'Kontrolle nicht bestanden (Nacharbeit)',
    ])
    // The rework is done and the next check due: the check itself is the open point again.
    expect(words(order({ qualityCheckRefusal: null, qualityCheckFailed: true }), read, NONE)).toEqual(['Qualitätskontrolle'])
  })

  // The server's stops (`billing.py`, STOP_*), each with its short words in every language.
  it.each(['de', 'fr', 'it', 'en'])('every stop only the order can settle has its words (%s)', async (lng) => {
    const { default: texts } = await import(`../../../../i18n/locales/${lng}/serviceOrderClosing.json`)
    expect(Object.keys(texts.stops).sort()).toEqual(
      ['car_not_received', 'clock_running', 'job_waits_for_answer', 'no_job_accepted', 'stopped_hours_not_decided', 'vin_missing', 'work_not_done'].map(
        (reason) => `service_order_billing_${reason}`,
      ),
    )
  })
})
