/**
 * KAN-809 — the planner's time, always Europe/Zurich, whatever the browser's
 * own zone: the API's instants are UTC, the day the page shows is Zurich
 * wall-clock (planning.md). The zone's own arithmetic is `shared/zurichTime.ts`.
 */
import { wallClock, ZURICH } from '../../shared/zurichTime'

export { minutesOf, shiftDay, wallClock, zurichInstant, zurichToday } from '../../shared/zurichTime'
export const PLANNER_ZONE = ZURICH

/** The minute of the shown day an instant falls on: before the day 0, after it 1440+. */
export function minuteOfDay(instant: string, day: string): number {
  const { date, time } = wallClock(instant)
  const [h, mi] = time.split(':').map(Number)
  const minute = h * 60 + mi
  if (date === day) return minute
  return date < day ? -1 : 24 * 60 + minute
}

/** An instant as the planner shows it: «dd.MM.yyyy HH:mm», Zurich time (the
 * Betrieb's day — the same in every UI language, FR-13). The UI/UX Specification's one
 * date-and-time pattern; `formatDateTime` and the workshop's `clockDateTime` write it too (KAN-1214). */
export function zurichDateTime(instant: string): string {
  const { date, time } = wallClock(instant)
  const [y, m, d] = date.split('-')
  return `${d}.${m}.${y} ${time}`
}

/** Minutes to «HH:MM». */
export function clockOf(minute: number): string {
  const m = ((minute % 1440) + 1440) % 1440
  return `${String(Math.floor(m / 60)).padStart(2, '0')}:${String(m % 60).padStart(2, '0')}`
}
