import type { WorktimePersonDays } from '../../api/types'
import { api } from '../../api/client'
import { BACKGROUND_REQUEST_HEADERS } from '../../shared/useNotifications'
import { worktimeKey, worktimePath } from './absenceQueries'

/** A person's days from one to another, both counted (KAN-1876). As a background request: today is read again
 * by itself, and must not keep an idle session alive. */
export const personDaysQuery = (dealershipId: string, userId: string, from: string, to: string) => ({
  queryKey: [...worktimeKey(dealershipId), 'days-of', userId, from, to],
  queryFn: () =>
    api.get<WorktimePersonDays>(`${worktimePath(dealershipId)}/people/${userId}/days?from=${from}&to=${to}`, BACKGROUND_REQUEST_HEADERS),
})

/** How often today, whose sum grows by itself, is read again while its page is looked at. */
export const TODAY_READ_AGAIN_MS = 60_000

export const personPresencesPath = (dealershipId: string, userId: string) => `${worktimePath(dealershipId)}/people/${userId}/presences`
export const correctionsPath = (dealershipId: string, presenceId: string) => `${worktimePath(dealershipId)}/presences/${presenceId}/corrections`
