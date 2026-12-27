import i18n from '../i18n'
import { api, ApiError } from '../api/client'
import type { ReferenceValueBatch, ReferenceValueRead } from '../api/types'

/**
 * KAN-940 — every reference list asked for within one task goes to the API as
 * one `GET /v1/reference-data?listCodes=…` (a DataLoader-style batch). A
 * stock detail labels eleven lists through several hooks and components;
 * asked one by one, each label showed «…» until its own request landed.
 *
 * Callers still ask per list — each TanStack query keeps its own
 * `['reference-data', <list>, …]` key, cache and invalidation — and get back
 * every value of that list, retired ones included. A list the server does not
 * carry rejects with a 404 `ApiError` for that list alone (what the per-list
 * read answered); a failed request rejects every list it carried.
 */

/** The server's cap on lists per request (`MAX_BATCH_LISTS`). */
export const REFERENCE_BATCH_MAX_LISTS = 25

interface Waiter {
  resolve: (rows: ReferenceValueRead[]) => void
  reject: (error: unknown) => void
}

let pending: Map<string, Waiter[]> | null = null

/** Every value of `listCode` (retired included), fetched together with every
 * other list asked for before the current task ends. */
export function loadReferenceList(listCode: string): Promise<ReferenceValueRead[]> {
  return new Promise((resolve, reject) => {
    if (pending === null) {
      pending = new Map()
      // A macrotask, not a microtask: React runs the passive effects that
      // start the queries of one commit after its microtasks have drained.
      setTimeout(flush, 0)
    }
    const waiters = pending.get(listCode)
    if (waiters) waiters.push({ resolve, reject })
    else pending.set(listCode, [{ resolve, reject }])
  })
}

/**
 * KAN-1059 — sends the batch queued so far now, instead of on its timer (which
 * then finds nothing to send). `api.get` calls `fetch` before its first await,
 * so the request has left when this returns.
 *
 * For the test harness (`src/test/setup.ts`): a list asked for at the end of a
 * render test is sent to that test's fake backend while it is still installed,
 * however late the batch's own timer would fire under load.
 */
export function sendQueuedReferenceBatch(): void {
  flush()
}

function flush() {
  const batch = pending
  pending = null
  if (batch === null) return
  const codes = [...batch.keys()]
  for (let i = 0; i < codes.length; i += REFERENCE_BATCH_MAX_LISTS) {
    void fetchChunk(codes.slice(i, i + REFERENCE_BATCH_MAX_LISTS), batch)
  }
}

async function fetchChunk(codes: string[], batch: Map<string, Waiter[]>) {
  const settle = (code: string, settleOne: (w: Waiter) => void) => batch.get(code)?.forEach(settleOne)
  let answer: ReferenceValueBatch
  try {
    const params = new URLSearchParams({ listCodes: codes.join(',') })
    answer = await api.get<ReferenceValueBatch>(`/reference-data?${params.toString()}`)
  } catch (error) {
    for (const code of codes) settle(code, (w) => w.reject(error))
    return
  }
  const lists = new Map(answer.lists.map((entry) => [entry.listCode, entry.items]))
  for (const code of codes) {
    const rows = lists.get(code)
    if (rows) settle(code, (w) => w.resolve(rows))
    else settle(code, (w) => w.reject(new ApiError(404, 'not_found', i18n.t('common.requestFailed'), { listCode: code })))
  }
}
