/**
 * KAN-814 part 4b — the technician's phone reads its times in the Betrieb's zone
 * (Europe/Zurich), whatever the phone's own zone, like the planner: the API's instants are
 * UTC. Minutes come as decimal strings and are shown as hours with two decimals, the
 * clock's unit whatever the Betrieb's unit for labour (the slice page, 3.3).
 */

import { wallClock, zurichToday } from '../../planning'

export const workshopKeys = {
  all: ['workshop'] as const,
  today: ['workshop', 'today'] as const,
  search: (query: string) => ['workshop', 'search', query] as const,
  job: (jobId: string) => ['workshop', 'job', jobId] as const,
}

/** «08:35», Zurich wall-clock. */
export function clockTime(instant: string): string {
  return wallClock(instant).time
}

/** Minutes (a decimal string or number) as hours with two decimals: «1.88». */
export function hoursOfMinutes(minutes: string | number): string {
  return (Number(minutes) / 60).toFixed(2)
}

/** Whether an instant falls on today's Zurich day. */
export function isToday(instant: string, now: Date = new Date()): boolean {
  return wallClock(instant).date === zurichToday(now)
}

/** The query the search sends: spaces kept, at least two letters (the server's own rule). */
export const MIN_SEARCH = 2
