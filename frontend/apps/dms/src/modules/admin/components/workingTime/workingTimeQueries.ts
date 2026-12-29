import type { WorktimeBreakList, WorktimePersonPatternsRead, WorktimeTemplateList } from '../../../../api/types'
import { api } from '../../../../api/client'

/** One prefix for all of it: a changed break changes what a template's week and a person's come to. */
export const workingTimeKey = (dealershipId: string) => ['working-time', dealershipId]
export const worktimePath = (dealershipId: string) => `/dealerships/${dealershipId}/worktime`

export const breaksQuery = (dealershipId: string) => ({
  queryKey: [...workingTimeKey(dealershipId), 'breaks'],
  queryFn: () => api.get<WorktimeBreakList>(`${worktimePath(dealershipId)}/breaks`),
  enabled: dealershipId !== '',
})

export const templatesQuery = (dealershipId: string) => ({
  queryKey: [...workingTimeKey(dealershipId), 'templates'],
  queryFn: () => api.get<WorktimeTemplateList>(`${worktimePath(dealershipId)}/templates`),
  enabled: dealershipId !== '',
})

export const personPatternsPath = (dealershipId: string, userId: string) => `${worktimePath(dealershipId)}/people/${userId}/patterns`

export const personPatternsQuery = (dealershipId: string, userId: string) => ({
  queryKey: [...workingTimeKey(dealershipId), 'people', userId],
  queryFn: () => api.get<WorktimePersonPatternsRead>(personPatternsPath(dealershipId, userId)),
  enabled: dealershipId !== '' && userId !== '',
})
