/**
 * KAN-814 part 4b — the technician's phone reads its times in the Betrieb's zone
 * (Europe/Zurich), whatever the phone's own zone, like the planner: the API's instants are
 * UTC. A clock's time is real time in hours and minutes, whatever the Betrieb's unit for
 * labour (the slice page, 3.3; check 49); minutes come as decimal strings.
 */

import type { TFunction } from 'i18next'
import { wallClock, zurichDateTime, zurichToday } from '../../planning'

export const workshopKeys = {
  all: ['workshop'] as const,
  today: ['workshop', 'today'] as const,
  search: (query: string) => ['workshop', 'search', query] as const,
  jobs: ['workshop', 'job'] as const,
  job: (jobId: string) => ['workshop', 'job', jobId] as const,
  /** What the phone's jobs sent (`jobChanges.ts`). */
  changes: ['workshop', 'change'] as const,
  /** A change of the order on its way, whichever of its jobs sent it (`useOrderChange`). */
  orderChange: (orderId: string) => ['workshop', 'change', 'order', orderId] as const,
  clockChange: ['workshop', 'change', 'clock'] as const,
}

/** «08:35», Zurich wall-clock. */
export function clockTime(instant: string): string {
  return wallClock(instant).time
}

/** «01.12.2026 13:34», Zurich wall-clock date and time (KAN-888: when a check was made; KAN-898:
 * every time on the desk's order page, so it reads in the same zone as the clocks). KAN-1214: the
 * UI/UX Specification's «dd.MM.yyyy HH:mm», the same in every UI language (FR-13), so it is the
 * planner's `zurichDateTime` itself — one helper for every date and time of an order. The locale
 * its callers pass is no longer read. */
export function clockDateTime(instant: string, _locale?: string): string {
  return zurichDateTime(instant)
}

/** Minutes (a decimal string or number) as hours and minutes, «1 h 53 min» or «35 min»,
 * rounded to the whole minute. */
export function clockDuration(t: TFunction, minutes: string | number): string {
  const whole = Math.round(Number(minutes))
  const hours = Math.floor(whole / 60)
  return hours > 0
    ? t('workshop.duration.hoursMinutes', { hours, minutes: whole % 60 })
    : t('workshop.duration.minutes', { minutes: whole })
}

/** Whether an instant falls on today's Zurich day. */
export function isToday(instant: string, now: Date = new Date()): boolean {
  return wallClock(instant).date === zurichToday(now)
}

/** The query the search sends: spaces kept, at least two letters (the server's own rule). */
export const MIN_SEARCH = 2
