import type { WorktimePersonDays } from '../../api/types'
import { api } from '../../api/client'
import { BACKGROUND_REQUEST_HEADERS } from '../../shared/useNotifications'
import { worktimeKey, worktimePath } from './absenceQueries'

/** A person's days from one to another, both counted (KAN-1876). `poll` for the one read that repeats by itself: a
 * background request, which must not keep an idle session alive. A period somebody opens is their activity and counts. */
export const personDaysQuery = (dealershipId: string, userId: string, from: string, to: string, { poll = false }: { poll?: boolean } = {}) => ({
  queryKey: [...worktimeKey(dealershipId), 'days-of', userId, from, to],
  queryFn: () =>
    api.get<WorktimePersonDays>(
      `${worktimePath(dealershipId)}/people/${userId}/days?from=${from}&to=${to}`,
      poll ? BACKGROUND_REQUEST_HEADERS : undefined,
    ),
})

/** How often today, whose sum grows by itself, is read again while its page is looked at. */
export const TODAY_READ_AGAIN_MS = 60_000

export const personPresencesPath = (dealershipId: string, userId: string) => `${worktimePath(dealershipId)}/people/${userId}/presences`
/** «Pause nicht gemacht» of one break of one day, or that taken back (KAN-1878). */
export const breakMarkPath = (dealershipId: string, userId: string, day: string, breakId: string) =>
  `${worktimePath(dealershipId)}/people/${userId}/days/${day}/breaks/${breakId}`
export const correctionsPath = (dealershipId: string, presenceId: string) => `${worktimePath(dealershipId)}/presences/${presenceId}/corrections`
