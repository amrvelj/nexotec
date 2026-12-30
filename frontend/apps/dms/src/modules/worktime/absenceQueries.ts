import type {
  WorktimeAbsenceChoiceList,
  WorktimeAbsenceList,
  WorktimeAbsencePeriodWrite,
  WorktimeAbsencePreview,
  WorktimeAbsenceRead,
  WorktimeLedPeople,
  WorktimePersonPatternsRead,
} from '../../api/types'
import { api } from '../../api/client'

export const worktimePath = (dealershipId: string) => `/dealerships/${dealershipId}/worktime`
/** The prefix of Verwaltung › Arbeitszeit too: a pattern, a break or a category changed there changes
 * what is read here, and an absence whether a category is in use. */
export const worktimeKey = (dealershipId: string) => ['working-time', dealershipId]

export const personAbsencesPath = (dealershipId: string, userId: string) => `${worktimePath(dealershipId)}/people/${userId}/absences`
export const absencePath = (dealershipId: string, absenceId: string) => `${worktimePath(dealershipId)}/absences/${absenceId}`

export const choicesQuery = (dealershipId: string) => ({
  queryKey: [...worktimeKey(dealershipId), 'absence-choices'],
  queryFn: () => api.get<WorktimeAbsenceChoiceList>(`${worktimePath(dealershipId)}/absence-choices`),
})

export const peopleILeadQuery = (dealershipId: string) => ({
  queryKey: [...worktimeKey(dealershipId), 'people-i-lead'],
  queryFn: () => api.get<WorktimeLedPeople>(`${worktimePath(dealershipId)}/people-i-lead`),
})

export const personAbsencesQuery = (dealershipId: string, userId: string) => ({
  queryKey: [...worktimeKey(dealershipId), 'absences-of', userId],
  queryFn: () => api.get<WorktimeAbsenceList>(personAbsencesPath(dealershipId, userId)),
})

/** The person's own working hours; Verwaltung reads them under the same key. */
export const patternsQuery = (dealershipId: string, userId: string) => ({
  queryKey: [...worktimeKey(dealershipId), 'people', userId],
  queryFn: () => api.get<WorktimePersonPatternsRead>(`${worktimePath(dealershipId)}/people/${userId}/patterns`),
})

export const absenceQuery = (dealershipId: string, absenceId: string) => ({
  queryKey: [...worktimeKey(dealershipId), 'absence', absenceId],
  queryFn: () => api.get<WorktimeAbsenceRead>(absencePath(dealershipId, absenceId)),
})

export interface PreviewAsked {
  userId: string
  categoryId: string
  period: WorktimeAbsencePeriodWrite
  /** The absence that is to be changed. */
  absenceId?: string
}

export const previewQuery = (dealershipId: string, asked: PreviewAsked | null) => ({
  queryKey: [...worktimeKey(dealershipId), 'absence-preview', asked],
  queryFn: () => {
    const { userId, categoryId, period, absenceId } = asked!
    const params = new URLSearchParams({ categoryId, firstDay: period.firstDay, lastDay: period.lastDay, part: period.part })
    if (period.startsAt) params.set('startsAt', period.startsAt)
    if (period.endsAt) params.set('endsAt', period.endsAt)
    for (const weekday of period.weekdays ?? []) params.append('weekdays', String(weekday))
    for (const day of period.excludedDays) params.append('excludedDays', day)
    if (absenceId) params.set('absenceId', absenceId)
    return api.get<WorktimeAbsencePreview>(`${worktimePath(dealershipId)}/people/${userId}/absence-preview?${params}`)
  },
  enabled: asked !== null,
})
