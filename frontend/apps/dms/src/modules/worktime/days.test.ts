import { describe, expect, it } from 'vitest'
import { rangeOf, readDay, shownDays, signedHoursMinutes } from './days'
import { formToTimes, presenceToForm } from './presenceForm'
import { aDay, dayOff } from './test/dayFixtures'

describe('the days of «Meine Zeit» (KAN-1876)', () => {
  it('runs a week from Monday to Sunday and a month from its first to its last day', () => {
    expect(rangeOf('week', '2027-01-04')).toEqual({ from: '2027-01-04', to: '2027-01-10' })
    expect(rangeOf('week', '2027-01-03')).toEqual({ from: '2026-12-28', to: '2027-01-03' })
    expect(rangeOf('month', '2028-02-15')).toEqual({ from: '2028-02-01', to: '2028-02-29' })
    expect(rangeOf('month', '2026-12-31')).toEqual({ from: '2026-12-01', to: '2026-12-31' })
  })

  it('takes nothing for a day that is none', () => {
    expect(readDay('2027-01-07')).toBe('2027-01-07')
    for (const wrong of [null, '', '2027-02-30', '07.01.2027', '1999-12-31', '2200-01-01', '2027-01-07T00:00']) expect(readDay(wrong)).toBeNull()
  })

  it('leaves out a weekend that says nothing, and no other day', () => {
    const [saturday, sunday] = ['2027-01-09', '2027-01-10']
    const shown = (...items: ReturnType<typeof aDay>[]) => shownDays(items, null).map((item) => item.day)
    expect(shown(dayOff('2027-01-08'), dayOff(saturday), dayOff(sunday))).toEqual(['2027-01-08'])
    expect(shown(aDay(saturday))).toEqual([saturday])
    expect(shown(dayOff(sunday, { may: { add: true, addNeedsReason: true } }))).toEqual([sunday])
    expect(shownDays([dayOff(sunday)], sunday)).toHaveLength(1)
  })

  it('writes the sign, and none for nothing', () => {
    expect([11, -3, 0, 82].map(signedHoursMinutes)).toEqual(['+0:11', '−0:03', '0:00', '+1:22'])
  })
})

describe('the times of a presence as a form', () => {
  it('sends a time nobody changed back as the instant it was, in the hour the clock runs through twice too', () => {
    // 02:30 in summer time, 31 October 2027: the wall clock alone would say 02:30 in winter time.
    const night = { startedAt: '2027-10-30T20:00:00Z', endedAt: '2027-10-31T00:30:00Z' }
    const form = presenceToForm(night)
    expect(form).toEqual({ start: '22:00', end: '02:30', endsNextDay: true })
    expect(formToTimes(form, '2027-10-30', night)).toEqual(night)
    expect(formToTimes({ ...form, start: '21:00' }, '2027-10-30', night)).toEqual({ ...night, startedAt: '2027-10-30T21:00:00+02:00' })
  })

  it('puts a «Gehen» after midnight on the next day', () => {
    expect(formToTimes({ start: '22:00', end: '02:00', endsNextDay: true }, '2027-01-08')).toEqual({
      startedAt: '2027-01-08T22:00:00+01:00',
      endedAt: '2027-01-09T02:00:00+01:00',
    })
    expect(formToTimes({ start: '07:28', end: '', endsNextDay: false }, '2027-01-08').endedAt).toBeNull()
  })
})
