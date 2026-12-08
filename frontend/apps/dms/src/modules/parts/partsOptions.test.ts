import { describe, expect, it } from 'vitest'
import { ApiError } from '../../api/client'
import { isRefused, retryUnlessRefused } from './partsOptions'

// KAN-1078: a refused read (403) is said at once as the app's refusal; it is never retried.
describe('a refused Parts read', () => {
  const refused = new ApiError(403, 'forbidden', 'no', null)
  const failed = new ApiError(500, 'internal_error', 'boom', null)

  it('is a refusal only on 403', () => {
    expect(isRefused(refused)).toBe(true)
    expect(isRefused(failed)).toBe(false)
    expect(isRefused(new Error('network'))).toBe(false)
  })

  it('is not retried; any other failure is, three times', () => {
    expect(retryUnlessRefused(0, refused)).toBe(false)
    expect([0, 1, 2, 3].map((count) => retryUnlessRefused(count, failed))).toEqual([true, true, true, false])
  })
})
