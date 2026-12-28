import { MutationCache, QueryClient } from '@tanstack/react-query'
import { afterEach, describe, expect, it } from 'vitest'
import { forgetChanges, KEPT, type JobChange } from './jobChanges'
import { workshopKeys } from './workshopTime'

// KAN-1702 (ADR-505): a change of a job is kept without an end, so that its refusal can be read on
// another screen. What has nothing left to say goes with the next change.

const client = new QueryClient()
afterEach(() => client.clear())

const change = (jobId: string, key: string): JobChange => ({
  key,
  pressed: () => key,
  job: { jobId, jobName: 'Ölwechsel', jobAdditionNumber: null, plate: 'BE 1', orderNumber: 'A-1' },
  positionText: '',
  fallbackKey: 'common.requestFailed',
})

/** Sends a change and leaves it saved, refused or on its way. */
async function sent(jobId: string, key: string, as: 'success' | 'error' | 'pending') {
  const cache: MutationCache = client.getMutationCache()
  const mutation = cache.build<unknown, unknown, JobChange, unknown>(client, {
    mutationKey: workshopKeys.clockChange,
    mutationFn: () =>
      as === 'success' ? Promise.resolve() : as === 'error' ? Promise.reject(new Error('refused')) : new Promise(() => {}),
    ...KEPT,
  })
  const done = mutation.execute(change(jobId, key)).catch(() => {})
  if (as !== 'pending') await done
}

const kept = () =>
  client.getMutationCache().getAll().map(({ state }) => {
    const { job, key } = state.variables as JobChange
    return `${job.jobId} ${key} ${state.status}`
  })

describe('what the phone keeps of the changes sent before', () => {
  it('drops what was saved, on any job, and the job’s own refusals; keeps another job’s and what is on its way', async () => {
    await sent('job-1', 'start', 'success')
    await sent('job-1', 'done', 'error')
    await sent('job-1', 'pause', 'pending')
    await sent('job-2', 'start', 'success')
    await sent('job-2', 'done', 'error')

    forgetChanges(client, 'job-1')

    expect(kept()).toEqual(['job-1 pause pending', 'job-2 done error'])
  })

  it('drops the refusal of the button named, not of the job’s other buttons', async () => {
    await sent('job-1', 'start', 'error')
    await sent('job-1', 'done', 'error')

    forgetChanges(client, 'job-1', 'start')

    expect(kept()).toEqual(['job-1 done error'])
  })
})
