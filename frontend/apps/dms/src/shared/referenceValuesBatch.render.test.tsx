// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { renderHook, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider, useQueries } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import { ApiError } from '../api/client'
import { installFakeBackend, referenceDataReads, status, type FakeRoute } from '../test/fakeBackend'
import { fetchActiveReferenceValues, fetchAllReferenceValues } from './useReferenceValueOptions'
import { REFERENCE_BATCH_MAX_LISTS } from './referenceValuesBatch'

// KAN-940 — a stock detail asked `/reference-data/<list>` once per list
// (eleven requests, 0.5–1.8 s each on staging) and showed «…» until each had
// landed. Lists asked for together now travel in one request, while every
// list keeps its own query key.

function value(listCode: string, valueCode: string, active = true) {
  return {
    id: `${listCode}-${valueCode}`, listCode, valueCode,
    labelDe: valueCode, labelFr: valueCode, labelIt: valueCode, labelEn: valueCode,
    sortOrder: 0, active, version: 1,
  }
}

const listRoute: FakeRoute = {
  method: 'GET',
  match: /^\/reference-data\/[a-z0-9_]+$/,
  handler: (req) => {
    const listCode = req.pathname.split('/').pop()!
    if (listCode === 'missing') return status(404, { error: { code: 'not_found', message: listCode } })
    return { items: [value(listCode, 'a'), value(listCode, 'retired', false)], nextCursor: null }
  },
}

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>
}

describe('reference lists asked together travel in one request (KAN-940)', () => {
  it('answers N lists, each under its own query key, with one HTTP call', async () => {
    const backend = installFakeBackend([listRoute])
    const lists = ['fuel_type', 'body_style', 'drivetrain', 'transmission', 'vehicle_kind']
    const { result } = renderHook(
      () =>
        useQueries({
          queries: lists.map((list) => ({
            queryKey: ['reference-data', list, 'all'],
            queryFn: () => fetchAllReferenceValues(list),
          })),
        }),
      { wrapper },
    )
    await waitFor(() => expect(result.current.every((r) => r.isSuccess)).toBe(true))
    expect(backend.calls.filter((c) => c.pathname.startsWith('/reference-data'))).toHaveLength(1)
    expect(backend.callsTo(/^\/reference-data$/)[0].params.get('listCodes')?.split(',').sort()).toEqual([...lists].sort())
    result.current.forEach((r, i) => expect(r.data?.every((row) => row.listCode === lists[i])).toBe(true))
  })

  it('gives a picker the active values and a label lookup every value, from one request', async () => {
    const backend = installFakeBackend([listRoute])
    const [active, all] = await Promise.all([fetchActiveReferenceValues('colour'), fetchAllReferenceValues('colour')])
    expect(active.map((row) => row.valueCode)).toEqual(['a'])
    expect(all.map((row) => row.valueCode)).toEqual(['a', 'retired'])
    expect(referenceDataReads(backend, 'colour')).toHaveLength(1)
    expect(referenceDataReads(backend, 'colour')[0].params.get('listCodes')).toBe('colour')
  })

  it('fails a list the server does not carry with a 404 of its own, the others answered', async () => {
    installFakeBackend([listRoute])
    const [known, missing] = await Promise.allSettled([fetchAllReferenceValues('fuel_type'), fetchAllReferenceValues('missing')])
    expect(known.status).toBe('fulfilled')
    expect(missing.status).toBe('rejected')
    const error = (missing as PromiseRejectedResult).reason
    expect(error).toBeInstanceOf(ApiError)
    expect((error as ApiError).status).toBe(404)
  })

  it('fails every list of a request that failed', async () => {
    installFakeBackend([{ method: 'GET', match: /^\/reference-data$/, handler: () => status(500, {}) }])
    const results = await Promise.allSettled([fetchAllReferenceValues('fuel_type'), fetchAllReferenceValues('body_style')])
    expect(results.map((r) => r.status)).toEqual(['rejected', 'rejected'])
  })

  it('splits more lists than the server takes into requests of its cap', async () => {
    const backend = installFakeBackend([listRoute])
    const lists = Array.from({ length: REFERENCE_BATCH_MAX_LISTS + 3 }, (_, i) => `list_${i}`)
    const rows = await Promise.all(lists.map((list) => fetchAllReferenceValues(list)))
    expect(rows.every((r) => r.length === 2)).toBe(true)
    const reads = backend.callsTo(/^\/reference-data$/)
    expect(reads.map((c) => c.params.get('listCodes')!.split(',').length)).toEqual([REFERENCE_BATCH_MAX_LISTS, 3])
  })
})
