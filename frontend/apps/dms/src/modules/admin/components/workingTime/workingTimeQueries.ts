import type { WorktimeBreakList, WorktimeTemplateList } from '../../../../api/types'
import { api } from '../../../../api/client'

/** One prefix for both lists: a changed break changes what a template's week comes to. */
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
