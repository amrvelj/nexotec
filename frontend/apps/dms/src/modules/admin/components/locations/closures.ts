import type { TFunction } from 'i18next'
import type { ClosureDayPart, ClosureKind, ClosureRead, WorktimeClosureHolidays, WorktimeClosurePerson } from '../../../../api/types'
import { api, ApiError } from '../../../../api/client'
import { retryUnlessRefused } from '../../../../shared/refusal'
import { formatDateOnly } from '../../../../shared/format'
import { workingTimeKey, worktimePath } from '../workingTime/workingTimeQueries'

/** KAN-1882 — the kinds of a location's own closed days, in the order they are shown. */
export const CLOSURE_KINDS: ClosureKind[] = ['extra_free_day', 'company_holidays']
export const DAY_PARTS: ClosureDayPart[] = ['whole', 'morning', 'afternoon']

export const closuresPath = (dealershipId: string, locationId: string) => `/dealerships/${dealershipId}/locations/${locationId}/closures`
export const closureHolidaysPath = (dealershipId: string, closureId: string) => `${worktimePath(dealershipId)}/closures/${closureId}/holidays`

/** Who has how many holiday days during these Betriebsferien. A manager's alone, a 404 for Nexotec staff. */
export const closureHolidaysQuery = (dealershipId: string, closureId: string) => ({
  queryKey: [...workingTimeKey(dealershipId), 'closures', closureId, 'holidays'],
  queryFn: () => api.get<WorktimeClosureHolidays>(closureHolidaysPath(dealershipId, closureId)),
  // Counted from the closure and the absences of the moment: a dialog never opens on an answer from before.
  staleTime: 0,
  gcTime: 0,
})

/** For a free day a 404 is an answer: nobody has holidays entered from it (KAN-1918). */
export const retryUnlessNotFound = (failureCount: number, error: unknown): boolean =>
  !(error instanceof ApiError && error.status === 404) && retryUnlessRefused(failureCount, error)

/** The people whose holidays a withdrawal removes, and those whose holidays it leaves: a change of them
 * waits for a decision. */
export function enteredHolidays(people: WorktimeClosurePerson[]) {
  const entered = people.filter((person) => person.absenceId !== null)
  return {
    removable: entered.filter((person) => person.state !== 'change_asked'),
    staying: entered.filter((person) => person.state === 'change_asked'),
  }
}

export function closureDays(closure: ClosureRead, t: TFunction, locale: string): string {
  const from = formatDateOnly(closure.startsOn, locale)
  return closure.startsOn === closure.endsOn ? from : t('locations.holidays.period', { from, to: formatDateOnly(closure.endsOn, locale) })
}

/** «Nachmittag, jedes Jahr»; empty for whole days of one year. */
export function closureNote(closure: ClosureRead, t: TFunction): string {
  return [
    closure.dayPart === 'whole' ? '' : t(`locations.holidays.dayParts.${closure.dayPart}`),
    closure.everyYear ? t('locations.holidays.everyYearShort') : '',
  ]
    .filter(Boolean)
    .join(', ')
}
