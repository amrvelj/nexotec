import type { TFunction } from 'i18next'
import type { WorktimePresenceWrite } from '../../api/types'
import { shiftDay, wallClock, zurichInstant, zurichToday } from '../../shared/zurichTime'

/** The server's own length (`corrections.REASON_MIN_LENGTH`). */
const REASON_MIN_LENGTH = 5
export const REASON_LENGTH = 500

/** The times of one presence as they are typed, on its day: Zurich wall-clock, never the browser's. */
export interface PresenceForm {
  start: string
  /** '' while there is none. */
  end: string
  /** The «Gehen» after midnight. */
  endsNextDay: boolean
}

export const EMPTY_PRESENCE: PresenceForm = { start: '', end: '', endsNextDay: false }

interface Times {
  startedAt: string
  endedAt: string | null
}

export function presenceToForm({ startedAt, endedAt }: Times): PresenceForm {
  const start = wallClock(startedAt)
  const end = endedAt === null ? null : wallClock(endedAt)
  return { start: start.time, end: end?.time ?? '', endsNextDay: end !== null && end.date !== start.date }
}

/** A time nobody changed goes back as the very instant it was, so an hour the clock runs through twice stays the one it is. */
export function formToTimes(form: PresenceForm, day: string, original?: Times): Pick<WorktimePresenceWrite, 'startedAt' | 'endedAt'> {
  const shown = original && presenceToForm(original)
  const endUnchanged = shown?.end === form.end && shown.endsNextDay === form.endsNextDay
  return {
    startedAt: shown?.start === form.start ? original!.startedAt : zurichInstant(day, form.start),
    endedAt: form.end === '' ? null : endUnchanged ? original!.endedAt : zurichInstant(form.endsNextDay ? shiftDay(day, 1) : day, form.end),
  }
}

/** Only from a day that is over has anybody left after its midnight. */
export const mayEndNextDay = (day: string) => day < zurichToday()

/** What is missing or cannot be, said beside its field. Whether a time is allowed is the server's to say. */
export function presenceProblems(t: TFunction, form: PresenceForm, day: string, { endNeeded }: { endNeeded: boolean }): { start?: string; end?: string } {
  return {
    start: form.start === '' ? t('shell.stamp.times.missingCome') : undefined,
    end:
      form.end === ''
        ? endNeeded
          ? t('shell.stamp.times.missingGo')
          : undefined
        : form.start !== '' && !form.endsNextDay && form.end < form.start
          ? t(mayEndNextDay(day) ? 'shell.stamp.times.goBeforeComeOrNextDay' : 'shell.stamp.times.goBeforeCome', { time: form.start })
          : undefined,
  }
}

export const reasonProblem = (t: TFunction, reason: string, needed: boolean) =>
  needed && reason.trim().length < REASON_MIN_LENGTH ? t('apiRefusal.reasons.worktime_reason_too_short') : undefined
