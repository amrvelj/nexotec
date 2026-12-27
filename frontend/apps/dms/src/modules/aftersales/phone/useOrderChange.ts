import { useCallback, useEffect, useState } from 'react'
import { useIsMutating, useMutation, useQueryClient, type QueryClient, type UseQueryResult } from '@tanstack/react-query'
import { NoAnswerError } from '../../../api/client'
import type { WorkshopJobRead } from '../../../api/types'
import { workshopKeys } from './workshopTime'

/** Which button is being saved, and what it sends under the order's version (If-Match). */
interface OrderChange {
  key: string
  send: (version: number) => Promise<void>
}

/** The newest version of the order any of its jobs on this phone has read. */
function newestVersion(queryClient: QueryClient, orderId: string): number {
  return queryClient
    .getQueriesData<WorkshopJobRead>({ queryKey: workshopKeys.jobs })
    .reduce((newest, [, job]) => (job?.serviceOrderId === orderId ? Math.max(newest, job.orderVersion) : newest), 0)
}

/**
 * KAN-1690 (ADR-467) — «Fertig» and «Wieder öffnen» are sent under the order's version, and the
 * order has one for all its jobs. They take turns: the next one, sent before the last one is
 * answered, would go out with the version before and come back as changed by somebody else, though
 * it was the technician's own change. `pending` says so to every button that changes the order, on
 * whichever of its jobs the phone shows:
 *
 * - while a change of the order is on its way (a mutation, so it is known after the screen that sent
 *   it is left);
 * - while this job was read before the order's newest version, a job opened again from memory for one;
 *   it is read again at once;
 * - after a change nobody answered (KAN-1719), until the job is read again: it may have been saved, and
 *   moved the version. When that reading fails, the changes wait for one that does not.
 *
 * Start and stop do not move the version (`services/clocks.py`), so they neither wait nor are waited for.
 */
export function useOrderChange({ data: job, dataUpdatedAt, isFetching, isError, refetch }: UseQueryResult<WorkshopJobRead>) {
  const queryClient = useQueryClient()
  const orderId = job?.serviceOrderId ?? ''
  const version = job?.orderVersion ?? 0
  const mutationKey = workshopKeys.orderChange(orderId)
  const [unreadSince, setUnreadSince] = useState<number | null>(null)
  // Under the change's own key, so that it holds what the change held, without a gap between the two.
  const { mutate: readOrderAgain } = useMutation({
    mutationKey: [...mutationKey, 'read-again'],
    mutationFn: async () => {
      const read = await refetch()
      setUnreadSince(read.isError ? read.dataUpdatedAt : null)
    },
    networkMode: 'always',
  })
  const { mutateAsync, isPending, variables } = useMutation({
    mutationKey,
    mutationFn: async ({ send }: OrderChange) => {
      try {
        await send(version)
      } catch (cause) {
        // Its words do not wait for the reading.
        if (cause instanceof NoAnswerError) readOrderAgain()
        throw cause
      }
    },
    // Without a connection the change fails now and says so; it is not kept back and sent later, unseen.
    networkMode: 'always',
  })
  const changing = useIsMutating({ mutationKey }) > 0
  const behind = job !== undefined && version < newestVersion(queryClient, orderId)
  const pending = changing || behind || (unreadSince !== null && unreadSince === dataUpdatedAt)

  // Once: a reading that failed is said by the screen, with its «Neu laden».
  const readAgain = behind && !isFetching && !isError
  useEffect(() => {
    if (readAgain) void refetch()
  }, [readAgain, refetch])

  /** Sends one change; nothing while another is on its way. */
  const change = async (key: string, send: OrderChange['send']): Promise<void> => {
    if (pending || queryClient.isMutating({ mutationKey }) > 0) return
    await mutateAsync({ key, send })
  }

  /** An action's answer carries the job as it is now. One made before the order's newest version is
   * not shown over it: a clock's answer that arrives after «Fertig»'s. The job is read again then. */
  const show = useCallback(
    async (next: WorkshopJobRead) => {
      const queryKey = workshopKeys.job(next.jobId)
      // A reading under way was asked before this answer.
      await queryClient.cancelQueries({ queryKey })
      const shown = queryClient.getQueryData<WorkshopJobRead>(queryKey)
      if (shown && next.orderVersion < shown.orderVersion) {
        void queryClient.invalidateQueries({ queryKey })
        return
      }
      // The answer comes without the plate (part 4a); the job's read carries it whether or not the
      // car is here (ADR-361), so the shown plate is kept.
      queryClient.setQueryData<WorkshopJobRead>(queryKey, { ...next, plate: shown?.plate ?? next.plate })
    },
    [queryClient],
  )

  return {
    /** No change of the order can be sent now. */
    pending,
    /** The change this screen is saving: its button says so. */
    saving: isPending ? variables.key : null,
    change,
    show,
  }
}
