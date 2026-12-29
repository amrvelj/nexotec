import { describe, expect, it } from 'vitest'
import { daysToForm, formToDays, mondayOf, proposedDay, shiftedDay, type DayForm, weekOn, weekToForm, weekdaysText, withSecondWeek, workingDaysText } from './weekForm'

// KAN-1872 — the week's form of a template and a pattern, mirroring the API's checks
// (`worktime_pattern_invalid`) so a slip is named at its day before it is sent.

const day = (weekday: number, extra: object = {}) => ({ weekday, startsAt: '07:30:00', endsAt: '12:00:00', secondStartsAt: '13:00:00', secondEndsAt: '17:00:00', ...extra })
const form = (extra: Partial<DayForm>): DayForm => ({ works: true, startsAt: '08:00', endsAt: '12:00', secondStartsAt: '13:00', secondEndsAt: '17:00', ...extra })

describe('a working week as a form', () => {
  it('round-trips both weeks; a day not worked is not sent', () => {
    const weeks = daysToForm([day(1), { ...day(5, { secondStartsAt: null, secondEndsAt: null }), week: 1 }, { ...day(6), week: 2 }])
    expect([weeks[1][2].works, weeks[1][6].works, weeks[2][6].works]).toEqual([false, false, true])
    const monday = { week: 1, weekday: 1, startsAt: '07:30', endsAt: '12:00', secondStartsAt: '13:00', secondEndsAt: '17:00' }
    const friday = { ...monday, weekday: 5, secondStartsAt: null, secondEndsAt: null }
    expect(formToDays(weeks, true)).toEqual({ days: [monday, friday, { ...monday, week: 2, weekday: 6 }], invalid: [] })
    // Without the rhythm the second week is neither sent nor judged.
    expect(formToDays({ ...weeks, 2: { ...weeks[2], 6: form({ endsAt: '' }) } }, false)).toEqual({ days: [monday, friday], invalid: [] })
  })

  it.each([
    ['ends before it starts', { startsAt: '12:00', endsAt: '08:00' }],
    ['has no end', { endsAt: '' }],
    ['starts again before the first interval ends', { secondStartsAt: '11:00' }],
    ['starts again as the first interval ends', { secondStartsAt: '12:00' }],
    ['has half a second interval', { secondEndsAt: '' }],
    ['ends the second interval before it starts', { secondEndsAt: '12:30' }],
  ])('names every day that %s', (_why, wrong) => {
    const week = { ...weekToForm([day(1)]), 3: form(wrong), 5: form(wrong) }
    const { days, invalid } = formToDays({ 1: week, 2: week }, true)
    expect(invalid).toEqual([{ week: 1, weekday: 3 }, { week: 1, weekday: 5 }, { week: 2, weekday: 3 }, { week: 2, weekday: 5 }])
    expect(days.map((d) => [d.week, d.weekday])).toEqual([[1, 1], [2, 1]])
  })

  it('starts the second week as a copy of the first, and keeps one already entered', () => {
    const weeks = daysToForm([day(1)])
    expect(withSecondWeek(weeks)[2]).toEqual(weeks[1])
    const entered = daysToForm([day(1), { ...day(6), week: 2 }])
    expect(withSecondWeek(entered)).toBe(entered)
  })

  it('proposes the hours of the worked day before, else of the next, else a common day', () => {
    const week = { ...weekToForm([day(2), day(4)]), 4: form({}) }
    expect(proposedDay(week, 3).startsAt).toBe('07:30')
    expect(proposedDay(week, 6)).toEqual(form({}))
    expect(proposedDay(week, 1).startsAt).toBe('07:30')
    expect(proposedDay(weekToForm([]), 1)).toMatchObject({ works: true, startsAt: '07:30', secondEndsAt: '17:00' })
  })

  it('writes the days short, three in a row as a span', () => {
    const name = (weekday: number) => ['Mo', 'Di', 'Mi', 'Do', 'Fr', 'Sa', 'So'][weekday - 1]
    const written = [[1, 2, 3, 4, 5], [5, 1, 4, 3], [6, 7], [6], []].map((weekdays) => weekdaysText(weekdays, name))
    expect(written).toEqual(['Mo–Fr', 'Mo, Mi–Fr', 'Sa, So', 'Sa', ''])
  })
})

describe('the two-week rhythm', () => {
  it('starts week 1 on the Monday of the first day and alternates, over the year end and before it', () => {
    expect(mondayOf('2027-01-01')).toBe('2026-12-28')
    expect(mondayOf('2027-01-04')).toBe('2027-01-04')
    expect(mondayOf('2027-01-10')).toBe('2027-01-04')
    expect(shiftedDay('2027-03-01', -1)).toBe('2027-02-28')
    const days = ['2026-12-31', '2027-01-03', '2027-01-04', '2027-01-10', '2027-01-11', '2026-12-27', '2027-04-05']
    expect(days.map((day) => weekOn('2026-12-28', day))).toEqual([1, 1, 2, 2, 1, 2, 1])
  })

  it('names the working days of both weeks, and a week without any', () => {
    const name = (weekday: number) => 'MDMDFSS'[weekday - 1]
    const day = (week: number, weekday: number) => ({ week, weekday })
    expect(workingDaysText({ twoWeeks: false, days: [day(1, 1), day(1, 2), day(1, 3)] }, name, 'frei')).toBe('M–M')
    expect(workingDaysText({ twoWeeks: true, days: [day(1, 5)] }, name, 'frei')).toBe('F / frei')
  })
})
