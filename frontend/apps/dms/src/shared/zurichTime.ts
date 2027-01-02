/**
 * The Betrieb's own clock, Europe/Zurich, whatever the browser's zone (KAN-809): the API's instants are UTC, the
 * day and the time a planner or a presence shows are Zurich wall-clock. Intl does the zone arithmetic; no library.
 */
import { wallClockIn } from './format'

export const ZURICH = 'Europe/Zurich'

/** An instant as Zurich wall-clock date and time. */
export function wallClock(instant: string | Date): { date: string; time: string } {
  return wallClockIn(instant, ZURICH)
}

/** Zurich's offset from UTC at an instant, in minutes. */
function offsetAt(utcMillis: number): number {
  const { date, time } = wallClock(new Date(utcMillis))
  const [y, m, d] = date.split('-').map(Number)
  const [h, mi] = time.split(':').map(Number)
  return (Date.UTC(y, m - 1, d, h, mi) - Math.floor(utcMillis / 60000) * 60000) / 60000
}

/** A Zurich wall-clock date and time as an ISO instant with its offset. A time
 * that does not exist (the hour the clock skips in spring) is written with the
 * offset after the change, so it names the instant an hour earlier (02:30 →
 * 01:30 local); a time that exists twice (autumn) is read as the one after the
 * change, in winter time. */
export function zurichInstant(date: string, time: string): string {
  const [y, m, d] = date.split('-').map(Number)
  const [h, mi] = time.split(':').map(Number)
  const naive = Date.UTC(y, m - 1, d, h, mi)
  let offset = offsetAt(naive - offsetAt(naive) * 60000)
  if (offsetAt(naive - offset * 60000) !== offset) offset = offsetAt(naive)
  const sign = offset >= 0 ? '+' : '-'
  const abs = Math.abs(offset)
  const hh = String(Math.floor(abs / 60)).padStart(2, '0')
  const mm = String(abs % 60).padStart(2, '0')
  return `${date}T${time}:00${sign}${hh}:${mm}`
}

/** Today in Zurich, as YYYY-MM-DD. */
export function zurichToday(now: Date = new Date()): string {
  return wallClock(now).date
}

/** A YYYY-MM-DD day moved by a number of days. */
export function shiftDay(day: string, days: number): string {
  const [y, m, d] = day.split('-').map(Number)
  const moved = new Date(Date.UTC(y, m - 1, d + days))
  const mm = String(moved.getUTCMonth() + 1).padStart(2, '0')
  const dd = String(moved.getUTCDate()).padStart(2, '0')
  return `${moved.getUTCFullYear()}-${mm}-${dd}`
}

/** «HH:MM» to minutes. */
export function minutesOf(time: string): number {
  const [h, mi] = time.split(':').map(Number)
  return h * 60 + mi
}
