import type { WorktimeDay } from '../../../../api/types'

/**
 * A working week as a form (KAN-1872), for a template and a person's pattern: one
 * entry per ISO weekday (1 = Monday … 7 = Sunday) with an optional second interval
 * after the midday break. The API holds a row per worked weekday, in week 1 or, in a
 * two-week rhythm, week 2; a weekday it does not list is not worked. Local wall-clock
 * times to the minute (Europe/Zurich), never instants.
 */
export const WEEKDAYS = [1, 2, 3, 4, 5, 6, 7] as const
export type WeekNumber = 1 | 2

export interface DayForm {
  works: boolean
  startsAt: string
  endsAt: string
  /** The second interval, empty when there is none. */
  secondStartsAt: string
  secondEndsAt: string
}

export type WeekForm = Record<number, DayForm>
export type WeeksForm = Record<WeekNumber, WeekForm>

/** What a week's form reads of a day; the planner's days, which name no week, too. */
type Hours = Omit<WorktimeDay, 'week'>

const OFF: DayForm = { works: false, startsAt: '', endsAt: '', secondStartsAt: '', secondEndsAt: '' }
/** Proposed for the first day entered, in the fields to be changed. */
const FIRST_DAY: DayForm = { works: true, startsAt: '07:30', endsAt: '12:00', secondStartsAt: '13:00', secondEndsAt: '17:00' }

/** "07:30:00" → "07:30" (the API reads either; the screens show minutes). */
export const hhmm = (value: string | null | undefined): string => (value ? value.slice(0, 5) : '')

export function weekToForm(days: readonly Hours[]): WeekForm {
  const week = Object.fromEntries(WEEKDAYS.map((day) => [day, { ...OFF }])) as WeekForm
  for (const day of days) {
    week[day.weekday] = {
      works: true,
      startsAt: hhmm(day.startsAt),
      endsAt: hhmm(day.endsAt),
      secondStartsAt: hhmm(day.secondStartsAt),
      secondEndsAt: hhmm(day.secondEndsAt),
    }
  }
  return week
}

export const daysToForm = (days: readonly WorktimeDay[]): WeeksForm => ({
  1: weekToForm(days.filter((day) => day.week !== 2)),
  2: weekToForm(days.filter((day) => day.week === 2)),
})

const worksAtAll = (week: WeekForm) => WEEKDAYS.some((weekday) => week[weekday].works)

/** The second week starts as a copy of the first: mostly one day differs. One already entered stays. */
export const withSecondWeek = (weeks: WeeksForm): WeeksForm => (worksAtAll(weeks[2]) ? weeks : { ...weeks, 2: weeks[1] })

/** The hours proposed for a day that gets some: those of the worked day before it, else of the next one. */
export function proposedDay(week: WeekForm, weekday: number): DayForm {
  const before = WEEKDAYS.filter((day) => day < weekday && week[day].works).at(-1)
  const after = WEEKDAYS.find((day) => day > weekday && week[day].works)
  const model = before ?? after
  return model ? { ...week[model] } : { ...FIRST_DAY }
}

/** A day as the API takes it, or null when its times cannot be true — the API's own
 * `worktime_pattern_invalid`: each interval ends after it starts, the second starts
 * after the first ends. */
function dayToApi(week: WeekNumber, weekday: number, day: DayForm): WorktimeDay | null {
  if (!day.startsAt || !day.endsAt || day.startsAt >= day.endsAt) return null
  const hours = { week, weekday, startsAt: day.startsAt, endsAt: day.endsAt }
  if (!day.secondStartsAt && !day.secondEndsAt) return { ...hours, secondStartsAt: null, secondEndsAt: null }
  if (!day.secondStartsAt || !day.secondEndsAt) return null
  if (day.secondStartsAt <= day.endsAt || day.secondStartsAt >= day.secondEndsAt) return null
  return { ...hours, secondStartsAt: day.secondStartsAt, secondEndsAt: day.secondEndsAt }
}

export interface DayRef {
  week: WeekNumber
  weekday: number
}

/** The worked days as the API takes them, and every day whose times cannot be true. Without the
 * two-week rhythm the second week is not read. */
export function formToDays(weeks: WeeksForm, twoWeeks: boolean): { days: WorktimeDay[]; invalid: DayRef[] } {
  const days: WorktimeDay[] = []
  const invalid: DayRef[] = []
  for (const week of twoWeeks ? ([1, 2] as const) : ([1] as const)) {
    for (const weekday of WEEKDAYS) {
      const day = weeks[week][weekday]
      if (!day.works) continue
      const api = dayToApi(week, weekday, day)
      if (api) days.push(api)
      else invalid.push({ week, weekday })
    }
  }
  return { days, invalid }
}

/** «Mo–Fr», «Mo, Mi–Fr», «Sa, So»: three days in a row or more are one span. */
export function weekdaysText(weekdays: readonly number[], name: (weekday: number) => string): string {
  const runs: number[][] = []
  for (const weekday of [...weekdays].sort((a, b) => a - b)) {
    const run = runs.at(-1)
    if (run && run.at(-1) === weekday - 1) run.push(weekday)
    else runs.push([weekday])
  }
  return runs
    .flatMap((run) => (run.length > 2 ? [`${name(run[0])}–${name(run[run.length - 1])}`] : run.map(name)))
    .join(', ')
}
