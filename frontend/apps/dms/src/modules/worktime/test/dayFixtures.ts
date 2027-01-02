import type { WorktimeDayBreak, WorktimeDayRead, WorktimePersonDays, WorktimePresenceCorrectionRead, WorktimePresenceRead } from '../../../api/types'

// KAN-1876: a person's days as `GET …/people/{id}/days` answers them.

/** Zurich in winter. Written out, so the layout lane can load this file, which reads no style sheet. */
const zurichInstant = (day: string, time: string) => `${day}T${time}:00+01:00`

export const NO_MAY = { correct: false, correctNeedsReason: false, complete: false, completeNeedsReason: false }

export const presence = (day: string, start: string, end: string | null, extra: Partial<WorktimePresenceRead> = {}): WorktimePresenceRead => ({
  id: `p-${day}-${start}`,
  startedAt: zurichInstant(day, start),
  endedAt: end === null ? null : zurichInstant(day, end),
  startSource: 'phone',
  endSource: end === null ? null : 'desktop',
  endMissing: false,
  version: 2,
  corrections: [],
  may: NO_MAY,
  ...extra,
})

export const correction = (extra: Partial<WorktimePresenceCorrectionRead>): WorktimePresenceCorrectionRead => ({
  oldStartedAt: null,
  oldEndedAt: null,
  newStartedAt: '2027-01-07T06:31:00Z',
  newEndedAt: null,
  reason: null,
  byName: 'Marco Bianchi',
  byThePerson: true,
  at: '2027-01-11T07:00:00Z',
  ...extra,
})

/** «Znüni» from 09:00 to 09:20, taken (KAN-1878). */
export const aBreak = (extra: Partial<WorktimeDayBreak> = {}): WorktimeDayBreak => ({
  breakId: 'b-1',
  name: 'Znüni',
  startsAt: '09:00:00',
  endsAt: '09:20:00',
  countsAsWorkingTime: false,
  minutes: 20,
  taken: true,
  mark: null,
  may: { mark: false },
  ...extra,
})

const HOURS = [
  { startsAt: '07:30:00', endsAt: '12:00:00' },
  { startsAt: '13:00:00', endsAt: '17:00:00' },
]

export const aDay = (day: string, extra: Partial<WorktimeDayRead> = {}): WorktimeDayRead => ({
  day,
  targetMinutes: 490,
  actualMinutes: 490,
  differenceMinutes: 0,
  stamps: true,
  hours: HOURS,
  nonWorking: [],
  absences: [],
  presences: [],
  breaks: [],
  shortBreak: null,
  may: { add: false, addNeedsReason: false },
  ...extra,
})

export const dayOff = (day: string, extra: Partial<WorktimeDayRead> = {}) =>
  aDay(day, { targetMinutes: 0, actualMinutes: 0, hours: [], ...extra })

export const personDays = (items: WorktimeDayRead[], total: Partial<WorktimePersonDays['total']> = {}): WorktimePersonDays => ({
  userId: 'marco',
  userLabel: 'Marco Bianchi',
  items,
  total: { targetMinutes: 0, actualMinutes: 0, differenceMinutes: 0, throughDay: null, ...total },
})
