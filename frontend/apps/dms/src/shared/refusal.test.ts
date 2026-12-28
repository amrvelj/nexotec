import { describe, expect, it } from 'vitest'
import { ApiError, NoAnswerError } from '../api/client'
import { TooManyPagesError } from '../api/fetchEveryPage'
import { isRefused, retryUnlessRefused } from './refusal'

const apiError = (status: number) => new ApiError(status, 'code', 'message', null)

describe('a refusal is final (KAN-1084)', () => {
  it('names a 403 as a refusal, and nothing else', () => {
    expect(isRefused(apiError(403))).toBe(true)
    for (const status of [400, 401, 404, 409, 422, 500, 503]) expect(isRefused(apiError(status))).toBe(false)
    expect(isRefused(new Error('network'))).toBe(false)
    expect(isRefused(undefined)).toBe(false)
  })

  it('never retries a refusal or a list past the page limit', () => {
    expect(retryUnlessRefused(0, apiError(403))).toBe(false)
    expect(retryUnlessRefused(0, new TooManyPagesError())).toBe(false)
  })

  it('asks once more for a reading nobody answered, which has waited its whole limit already (KAN-1719)', () => {
    expect([0, 1].map((failureCount) => retryUnlessRefused(failureCount, new NoAnswerError(false)))).toEqual([true, false])
  })

  it('tries anything else three times, as TanStack Query does by default', () => {
    for (const error of [apiError(500), apiError(404), new Error('network')]) {
      expect([0, 1, 2, 3].map((failureCount) => retryUnlessRefused(failureCount, error))).toEqual([true, true, true, false])
    }
  })
})

describe('a query with a `retry` of its own (KAN-1719)', () => {
  it('asks `retryUnlessRefused` for the count, so a missing answer is waited for twice, never four times', () => {
    const files = import.meta.glob('../**/*.{ts,tsx}', { query: '?raw', import: 'default', eager: true }) as Record<string, string>
    const own = Object.entries(files).filter(([path, source]) => !path.includes('.test.') && /failureCount\s*</.test(source))
    expect(own.map(([path]) => path)).toEqual(['./refusal.ts'])
  })
})
