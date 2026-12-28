import { useMutation, useMutationState, useQueryClient, type Mutation, type QueryClient } from '@tanstack/react-query'
import type { TFunction } from 'i18next'
import type { WorkshopJobRead } from '../../../api/types'
import { workshopKeys } from './workshopTime'

/**
 * A change sent from a job on the phone: «Fertig», «Wieder öffnen», a clock, a corrected time. It says
 * which button was pressed on which job, because its refusal may be read on another screen (KAN-1702).
 */
export interface JobChange {
  /** The button, which says that it is being saved. */
  key: string
  /** The button's own words, in the language he reads by then. */
  pressed: (t: TFunction) => string
  job: Pick<WorkshopJobRead, 'jobId' | 'jobName' | 'jobAdditionNumber' | 'plate' | 'orderNumber'>
  positionText: string
  /** What is said when the refusal gives no reason of its own. */
  fallbackKey: string
}

/**
 * KAN-1702 (ADR-NEW-1702) — the app keeps what became of a change, not the page that sent it: a
 * technician on a weak connection is often on another screen when the answer arrives. A refused one, or
 * one nobody answered (KAN-1719), stays in the mutation cache until he closes it or the job is changed
 * again, whichever screen he is on, and is gone with the session (`auth/holderOfTheCache.ts`).
 *
 * `networkMode`: without a connection a change fails now and says so; it is not kept back and sent later, unseen.
 */
export const KEPT = { gcTime: Infinity, networkMode: 'always' } as const

/** The change a mutation sent; none for the reading that follows an unanswered one, under the same key. */
const changeOf = (mutation: Mutation): JobChange | undefined => mutation.state.variables as JobChange | undefined
const OF_A_JOB = { mutationKey: workshopKeys.changes, predicate: (mutation: Mutation) => changeOf(mutation) !== undefined }

export interface RefusedChange {
  id: number
  change: JobChange
  error: unknown
  /** He has read it. */
  dismiss: () => void
}

/** Every change of a job that was not saved, or perhaps not, the oldest first. */
export function useRefusedChanges(): RefusedChange[] {
  const cache = useQueryClient().getMutationCache()
  const refused = useMutationState({ filters: { ...OF_A_JOB, status: 'error' }, select: (mutation) => mutation })
  return refused.map((mutation) => ({
    id: mutation.mutationId,
    change: changeOf(mutation)!,
    error: mutation.state.error,
    dismiss: () => cache.remove(mutation),
  }))
}

/** The next change of a job takes the words of the ones before it away; `key` names the only one meant.
 * What was saved has nothing left to say, on whichever job: it goes too. */
export function forgetChanges(queryClient: QueryClient, jobId: string, key?: string) {
  const cache = queryClient.getMutationCache()
  for (const mutation of cache.findAll(OF_A_JOB)) {
    const change = changeOf(mutation)!
    const { status } = mutation.state
    const meant = change.job.jobId === jobId && (key === undefined || key === change.key)
    if (status === 'success' || (status !== 'pending' && meant)) cache.remove(mutation)
  }
}

/** The clocks' changes. They do not move the order's version, so they take no turn (`useOrderChange`). */
export function useClockChange() {
  const { mutateAsync, isPending, variables } = useMutation({
    mutationKey: workshopKeys.clockChange,
    mutationFn: ({ send }: JobChange & { send: () => Promise<void> }) => send(),
    ...KEPT,
  })
  return { send: mutateAsync, saving: isPending ? variables.key : null }
}
