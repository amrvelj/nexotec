// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { installFakeBackend, type FakeRoute } from '../test/fakeBackend'
import type { ReferenceValueRead } from '../api/types'
import { loadReferenceList } from './referenceValuesBatch'

// KAN-1059 / KAN-1071 — ContractDetailPage's «renders the edit section in
// Italian» failed one run in two to three: a reference list asked for at the
// end of the previous test was still waiting for the batch's timer when that
// test's fake backend was uninstalled; under load the timer fired inside the
// next test, before it had a backend, and `src/test/setup.ts` failed it with
// «called fetch without a fake backend». The shared teardown now sends what
// the batch holds itself, while the test's backend is still installed.
//
// The two tests run in order and share `late`. The first queues a list read
// whose batch timer fires late (300 ms, as under load: later than the
// teardown's timer rounds); the second has no backend and waits past it.
// Before the fix, the second test's teardown failed naming the batch request,
// and the first test's read never settled.

const listRoute: FakeRoute = {
  method: 'GET',
  match: /^\/reference-data\/[a-z0-9_]+$/,
  handler: (req) => {
    const listCode = req.pathname.split('/').pop()!
    return {
      items: [
        {
          id: `${listCode}-a`, listCode, valueCode: 'a',
          labelDe: 'a', labelFr: 'a', labelIt: 'a', labelEn: 'a',
          sortOrder: 0, active: true, version: 1,
        },
      ],
      nextCursor: null,
    }
  },
}

let late: { rows: ReferenceValueRead[] | null; failed: unknown } = { rows: null, failed: null }

describe('a reference read queued at the end of a test is answered by that test (KAN-1059)', () => {
  it('queues a list read whose batch timer would fire after the teardown', () => {
    installFakeBackend([listRoute])
    const realSetTimeout = globalThis.setTimeout
    // The batch schedules its send with the setTimeout of the moment it is
    // asked: make that one fire late, as a loaded machine does.
    globalThis.setTimeout = ((handler: () => void) => realSetTimeout(handler, 300)) as unknown as typeof setTimeout
    try {
      loadReferenceList('fuel_type').then(
        (rows) => (late = { rows, failed: null }),
        (error: unknown) => (late = { rows: null, failed: error }),
      )
    } finally {
      globalThis.setTimeout = realSetTimeout
    }
  })

  it('has its answer, sent to the first test’s backend, and sends nothing itself', async () => {
    // No backend here: a request sent now fails this test's teardown.
    await new Promise((resolve) => setTimeout(resolve, 500))
    expect(late.failed).toBeNull()
    expect(late.rows?.map((row) => row.valueCode)).toEqual(['a'])
  })
})
