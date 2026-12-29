import { useCallback, useLayoutEffect, useRef, useState } from 'react'
import { notifyManager, useQueryClient } from '@tanstack/react-query'
import { endTheSessionOfRequests } from '../api/client'

/**
 * KAN-1613, KAN-872: every loaded answer — rows, figures, a list's column registry — belongs to one
 * person in one Betrieb, and few query keys name either. So whoever changes the session says who
 * holds it next, before the new session is set: nothing loaded for the last holder is ever drawn
 * under the next, and an answer still in flight is cancelled. The same holder keeps everything (a
 * session read again), and a refused switch never gets here.
 *
 * On a change of Betrieb or user the screens stay mounted, and only once they have rendered without
 * the old answers do they ask again. `resetQueries` would ask at once, with what the old answers led
 * to, such as a sort by a figure the new Betrieb withholds.
 *
 * KAN-1645: the answer to a save still on its way reaches nobody (`endTheSessionOfRequests`), so it writes nothing
 * back, whichever way its page would; and no save of the next holder waits for it.
 *
 * KAN-1844: somebody signing in where nobody was (`signedIn`) ends what was asked before as well. The page asks «who
 * am I» when it opens, and an answer of the time before, a 401 or another person, would end or replace the session just
 * begun. A session read from the cookie the page opened with ends nothing: what was asked meanwhile went out under it.
 *
 * KAN-914: the Betrieb a Nexotec employee opens (`shared/commissioning`) changes hands the same way, with
 * `first` its holder from the start: a choice is a change of session's subject, though not of session.
 */
export function useHolderOfTheCache(first: string | null = null) {
  const queryClient = useQueryClient()
  const last = useRef<string | null>(first)
  const [emptied, setEmptied] = useState(0)
  useLayoutEffect(() => {
    if (emptied === 0) return
    // Behind the observers' own notices in the same queue. A screen that asked by itself meanwhile is not asked twice.
    notifyManager.schedule(() => void queryClient.refetchQueries({ type: 'active' }, { cancelRefetch: false }))
  }, [emptied, queryClient])
  return useCallback(
    (holder: string | null, signedIn = false) => {
      const before = last.current
      last.current = holder
      if (before === holder || (before === null && !signedIn)) return
      endTheSessionOfRequests()
      if (before === null || holder === null) {
        queryClient.clear()
        return
      }
      // What became of the last holder's changes is his too: a refusal names a customer's car (KAN-1702).
      queryClient.getMutationCache().clear()
      notifyManager.batch(() => queryClient.getQueryCache().getAll().forEach((query) => query.reset()))
      setEmptied((times) => times + 1)
    },
    [queryClient],
  )
}
