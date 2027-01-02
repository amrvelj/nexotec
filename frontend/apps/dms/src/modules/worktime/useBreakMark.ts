import { useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { api } from '../../api/client'
import type { WorktimeBreakMarkWrite, WorktimeDayRead } from '../../api/types'
import { useRefusal } from '../../shared/useRefusal'
import { worktimeKey } from './absenceQueries'
import { breakMarkPath } from './dayQueries'

/**
 * Says of one break of a day that it was not taken, or that it was after all (FR-Z-10; KAN-1878). `sending` is the break
 * whose word is on its way, until the day is read again: a second press must not find the button turned. The last
 * word holds on the server, so there is no version to send.
 */
export function useBreakMark({ dealershipId, userId, day }: { dealershipId: string; userId: string; day: string }) {
  const queryClient = useQueryClient()
  const { refusal, refuse, clear, reloadLabel } = useRefusal('worktime.saveError')
  const [sending, setSending] = useState<string | null>(null)
  const refresh = () => queryClient.invalidateQueries({ queryKey: worktimeKey(dealershipId) })

  const mark = async (breakId: string, taken: boolean) => {
    if (sending) return
    setSending(breakId)
    clear()
    try {
      await api.put<WorktimeDayRead>(breakMarkPath(dealershipId, userId, day, breakId), { taken } satisfies WorktimeBreakMarkWrite)
    } catch (err) {
      refuse(err)
    }
    // After a refusal too: the times of the day are not what this screen shows.
    await refresh()
    setSending(null)
  }
  const reload = () => {
    clear()
    void refresh()
  }
  return { mark, sending, refusal, clear, reload, reloadLabel }
}

export type BreakMarking = ReturnType<typeof useBreakMark>
