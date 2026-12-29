import { describe, expect, it } from 'vitest'
import type { WorktimePersonPatternsRead } from '../../api/types'
import { workEndOn } from './workEnd'

const day = (week: number, weekday: number, endsAt: string, secondEndsAt: string | null = null) => ({
  week, weekday, startsAt: '07:30:00', endsAt, secondStartsAt: secondEndsAt && '13:00:00', secondEndsAt, targetMinutes: 0,
})
const patterns = (twoWeeks: boolean, days: ReturnType<typeof day>[]) =>
  ({ current: { twoWeeks, weekOneStartsOn: '2027-03-22', days } }) as unknown as WorktimePersonPatternsRead

describe('the end of a day of work', () => {
  it('is the end of its last interval, and none on a day off or with unknown hours', () => {
    const week = patterns(false, [day(1, 1, '12:00:00', '17:00:00'), day(1, 2, '12:15:00')])
    expect(['2027-04-05', '2027-04-06', '2027-04-07'].map((date) => workEndOn(week, date))).toEqual(['17:00', '12:15', ''])
    expect(workEndOn({ current: null } as unknown as WorktimePersonPatternsRead, '2027-04-05')).toBe('')
    expect(workEndOn(undefined, '2027-04-05')).toBe('')
  })

  it('goes by the week of a two-week rhythm, over the change to summer time', () => {
    const rhythm = patterns(true, [day(1, 1, '12:00:00'), day(2, 1, '16:00:00')])
    expect(['2027-03-22', '2027-03-29', '2027-04-05'].map((date) => workEndOn(rhythm, date))).toEqual(['12:00', '16:00', '12:00'])
  })
})
