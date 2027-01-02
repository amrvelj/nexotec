import type { TFunction } from 'i18next'
import type { WorktimeDayBreak, WorktimeDayRead, WorktimePresenceCorrectionRead, WorktimePresenceRead } from '../../api/types'
import { formatDateOnly, formatHoursMinutes, formatMonth, isoWeekday, weekdayName } from '../../shared/format'
import { shiftDay, wallClock } from '../../shared/zurichTime'
import { dayText } from './dayText'

/**
 * The days of «Meine Zeit» as a screen shows them (KAN-1876, Z.04): which ones, and their words. No sum is made here:
 * target, actual and difference are the server's (`day_math.py`).
 */
export type DaysView = 'week' | 'month'

/** The Monday to Sunday, or the month, that holds `day`. */
export function rangeOf(view: DaysView, day: string): { from: string; to: string } {
  if (view === 'week') {
    const from = shiftDay(day, 1 - isoWeekday(day))
    return { from, to: shiftDay(from, 6) }
  }
  const from = `${day.slice(0, 8)}01`
  // Day 32 of a month always lies in the next one.
  return { from, to: shiftDay(`${shiftDay(from, 31).slice(0, 8)}01`, -1) }
}

/** A calendar day an address names, or null: anything may stand there. The bounds are the API's. */
export function readDay(param: string | null): string | null {
  if (!param || !/^\d{4}-\d{2}-\d{2}$/.test(param) || param < '2000-01-01' || param > '2199-12-31') return null
  return shiftDay(param, 0) === param ? param : null
}

/** Without a Saturday or Sunday that says nothing: no work, no time, no absence, and nothing the reader may do. */
export const shownDays = (items: WorktimeDayRead[], opened: string | null) =>
  items.filter(
    (item) =>
      isoWeekday(item.day) < 6 ||
      item.day === opened ||
      item.hours.length > 0 ||
      item.presences.length > 0 ||
      item.absences.length > 0 ||
      item.nonWorking.length > 0 ||
      item.may.add,
  )

/** By the hour it began: before noon, and from noon on. */
export function halvesOf(presences: WorktimePresenceRead[]): [WorktimePresenceRead[], WorktimePresenceRead[]] {
  const morning = (presence: WorktimePresenceRead) => wallClock(presence.startedAt).time < '12:00'
  return [presences.filter(morning), presences.filter((presence) => !morning(presence))]
}

/** «07:28 – 12:02», «22:00 – 02:00 (Di)» past midnight, «ab 07:28» without an end. */
export function timesText(t: TFunction, startedAt: string, endedAt: string | null, locale: string): string {
  const start = wallClock(startedAt)
  if (endedAt === null) return t('worktime.days.since', { time: start.time })
  const end = wallClock(endedAt)
  const nextDay = end.date === start.date ? '' : ` (${weekdayName(isoWeekday(end.date), locale)})`
  return `${start.time} – ${end.time}${nextDay}`
}

/** What somebody wrote by hand: the times before and after, who and when. */
export function correctionText(t: TFunction, correction: WorktimePresenceCorrectionRead, locale: string): string {
  const { oldStartedAt, oldEndedAt, newStartedAt, newEndedAt } = correction
  const at = wallClock(correction.at).date
  // With the year only where it is another one than the day's.
  const who = { name: correction.byName, day: dayText(at, locale, at.slice(0, 4) !== wallClock(newStartedAt).date.slice(0, 4)) }
  const now = timesText(t, newStartedAt, newEndedAt, locale)
  if (oldStartedAt === null) return t('worktime.days.added', { ...who, times: now })
  if (oldEndedAt === null && newEndedAt !== null && oldStartedAt === newStartedAt) {
    return t('worktime.days.ended', { ...who, time: wallClock(newEndedAt).time })
  }
  return t('worktime.days.corrected', { ...who, before: timesText(t, oldStartedAt, oldEndedAt, locale), times: now })
}

/** The breaks there is something to say of: the person was present during one, or somebody said it was not taken. One
 * that is ahead, or that they stamped out for, is none. */
export const breaksInDay = (day: WorktimeDayRead) => day.breaks.filter((rest) => rest.minutes > 0 || !rest.taken)

/** Whether «Notiz» has anything to say of the day. */
export const hasNotes = (day: WorktimeDayRead) =>
  day.nonWorking.length > 0 ||
  day.absences.length > 0 ||
  day.shortBreak !== null ||
  day.breaks.some((rest) => rest.mark) ||
  day.presences.some((presence) => presence.corrections.length > 0)

/** «…, bezahlt»: a paid break takes nothing off, as the sentence below the table says of the unpaid ones. */
export const withPaid = (t: TFunction, rest: WorktimeDayBreak, text: string) =>
  rest.countsAsWorkingTime ? t('worktime.breaks.paid', { text }) : text

/** Who said the last word on a break, and when. */
export function breakMarkText(t: TFunction, rest: WorktimeDayBreak, mark: NonNullable<WorktimeDayBreak['mark']>, day: string, locale: string): string {
  const at = wallClock(mark.at).date
  return t(rest.taken ? 'worktime.breaks.saidTaken' : 'worktime.breaks.saidNotTaken', {
    name: rest.name,
    by: mark.byName,
    day: dayText(at, locale, at.slice(0, 4) !== day.slice(0, 4)),
  })
}

/** «+0:11», «−0:03», «0:00». */
export const signedHoursMinutes = (minutes: number) => `${minutes > 0 ? '+' : minutes < 0 ? '−' : ''}${formatHoursMinutes(Math.abs(minutes))}`

/** «04.01. bis 08.01.2027», with the first one's year where it is another. */
export function rangeText(t: TFunction, from: string, to: string, locale: string): string {
  const first = formatDateOnly(from, locale)
  return t('worktime.period.range', { from: from.slice(0, 4) === to.slice(0, 4) ? first.slice(0, 6) : first, to: formatDateOnly(to, locale) })
}

/** «Januar 2027», «Janvier 2027». */
export function monthText(day: string, locale: string): string {
  const text = formatMonth(day, locale)
  return text.charAt(0).toLocaleUpperCase(locale) + text.slice(1)
}
