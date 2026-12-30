import type { TFunction } from 'i18next'
import type { WorktimeAbsencePeriodRead, WorktimeAbsencePeriodWrite } from '../../api/types'
import { formatDateOnly, weekdayName } from '../../shared/format'

/**
 * The period of an absence (KAN-1873, FR-Z-15) as a form and as text: from the first to the last day,
 * whole days, half of one or hours of one, or a weekly series with days taken out. Calendar days and
 * local times, never instants. The server judges it (`checked_period`); the form says beside its fields
 * what is missing.
 */
export const WEEKDAYS = [1, 2, 3, 4, 5, 6, 7] as const

export interface PeriodForm {
  firstDay: string
  lastDay: string
  length: 'whole' | 'half' | 'hours'
  half: 'morning' | 'afternoon'
  startsAt: string
  endsAt: string
  weekly: boolean
  weekdays: number[]
  excludedDays: string[]
}

export const EMPTY_PERIOD: PeriodForm = {
  firstDay: '',
  lastDay: '',
  length: 'whole',
  half: 'morning',
  startsAt: '',
  endsAt: '',
  weekly: false,
  weekdays: [],
  excludedDays: [],
}

/** "07:30:00" → "07:30". */
const hhmm = (time: string | null) => time?.slice(0, 5) ?? ''

export function periodToForm(period: WorktimeAbsencePeriodRead): PeriodForm {
  const { part } = period
  return {
    firstDay: period.firstDay,
    lastDay: period.lastDay,
    length: part === 'whole' || part === 'hours' ? part : 'half',
    half: part === 'afternoon' ? 'afternoon' : 'morning',
    startsAt: hhmm(period.startsAt),
    endsAt: hhmm(period.endsAt),
    weekly: period.weekdays !== null,
    weekdays: period.weekdays ?? [],
    excludedDays: period.excludedDays,
  }
}

export const isoWeekday = (day: string) => new Date(day).getUTCDay() || 7

/** Half a day, or hours, of one day: there is no last day to enter. */
export const isOneDay = (form: PeriodForm) => form.length !== 'whole' && !form.weekly

/** Whether a day lies in the period before any day is taken out. */
export const covers = (form: PeriodForm, day: string) =>
  day >= form.firstDay && day <= (isOneDay(form) ? form.firstDay : form.lastDay) && (!form.weekly || form.weekdays.includes(isoWeekday(day)))

export function formToPeriod(form: PeriodForm): WorktimeAbsencePeriodWrite {
  const hours = form.length === 'hours'
  return {
    firstDay: form.firstDay,
    lastDay: isOneDay(form) ? form.firstDay : form.lastDay,
    weekdays: form.weekly ? [...form.weekdays].sort((a, b) => a - b) : null,
    // A day taken out before the period was changed may lie outside it now.
    excludedDays: form.excludedDays.filter((day) => covers(form, day)).sort(),
    part: form.length === 'half' ? form.half : form.length,
    startsAt: hours ? form.startsAt : null,
    endsAt: hours ? form.endsAt : null,
  }
}

/** The last day follows a first day entered behind it. */
export const withFirstDay = (form: PeriodForm, firstDay: string): PeriodForm => ({
  ...form,
  firstDay,
  lastDay: form.lastDay === '' || form.lastDay < firstDay ? firstDay : form.lastDay,
})

export type PeriodField = 'firstDay' | 'lastDay' | 'startsAt' | 'endsAt' | 'weekdays'

/** What is missing, as keys of `worktime.missing`. */
export function periodProblems(form: PeriodForm): Partial<Record<PeriodField, string>> {
  const problems: Partial<Record<PeriodField, string>> = {}
  if (form.firstDay === '') problems.firstDay = 'firstDay'
  if (!isOneDay(form)) {
    if (form.lastDay === '') problems.lastDay = 'lastDay'
    else if (form.lastDay < form.firstDay) problems.lastDay = 'lastBeforeFirst'
  }
  if (form.length === 'hours') {
    if (form.startsAt === '') problems.startsAt = 'startsAt'
    if (form.endsAt === '') problems.endsAt = 'endsAt'
    else if (form.startsAt !== '' && form.endsAt <= form.startsAt) problems.endsAt = 'endsBeforeStart'
  }
  if (form.weekly && form.weekdays.length === 0) problems.weekdays = 'weekdays'
  return problems
}

/** «Do 06.05.2027», or «Do 06.05.» without the year. */
export function dayText(day: string, locale: string, withYear = true): string {
  const date = formatDateOnly(day, locale)
  return `${weekdayName(isoWeekday(day), locale)} ${withYear ? date : date.slice(0, 6)}`
}

/** «Do 06.05. bis Fr 07.05.2027», «Fr 16.07.2027, Vormittag», «jede Woche Mo, Di: …, ohne Mo 12.04.2027». */
export function periodText(t: TFunction, period: WorktimeAbsencePeriodRead, locale: string): string {
  const { firstDay, lastDay, weekdays, part } = period
  const sameYear = firstDay.slice(0, 4) === lastDay.slice(0, 4)
  let text =
    firstDay === lastDay
      ? dayText(firstDay, locale)
      : t('worktime.period.range', { from: dayText(firstDay, locale, !sameYear), to: dayText(lastDay, locale) })
  if (weekdays) text = t('worktime.period.weekly', { list: weekdays.map((weekday) => weekdayName(weekday, locale)).join(', '), range: text })
  const rest = [
    part === 'hours' ? t('worktime.period.hours', { from: hhmm(period.startsAt), to: hhmm(period.endsAt) }) : part !== 'whole' && t(`worktime.period.${part}`),
    period.excludedDays.length > 0 && t('worktime.period.without', { list: period.excludedDays.map((day) => dayText(day, locale)).join(', ') }),
  ]
  return [text, ...rest].filter(Boolean).join(', ')
}

export const samePeriod = (a: WorktimeAbsencePeriodRead, b: WorktimeAbsencePeriodRead) =>
  JSON.stringify(periodToForm(a)) === JSON.stringify(periodToForm(b))
