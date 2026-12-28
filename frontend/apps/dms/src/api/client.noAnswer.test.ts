import { readFileSync } from 'node:fs'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { api, ApiError, NoAnswerError, onApiWrite } from './client'
import { limitOf, LONG_LIMIT_MS, PROVIDER_LIMIT_MS, REQUEST_LIMIT_MS } from './requestLimits'

// KAN-1719: no request had a limit, so one that hung held a dialog, a queue of changes or a page for ever.

const NEVER = () => new Promise<Response>(() => {})
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })

let fetched: ReturnType<typeof vi.fn<typeof fetch>>
let writes: number
let unsubscribe: () => void

const server = (answer: typeof fetch) => {
  fetched = vi.fn(answer)
  vi.stubGlobal('fetch', fetched)
}
/** How the request ended, or 'waiting'. */
const watch = (request: Promise<unknown>) => {
  const seen: { end: unknown } = { end: 'waiting' }
  request.then(
    (value) => (seen.end = { value }),
    (error: unknown) => (seen.end = error),
  )
  return seen
}
const pass = (ms: number) => vi.advanceTimersByTimeAsync(ms)
const signal = () => fetched.mock.calls[0][1]!.signal!

beforeEach(() => {
  vi.useFakeTimers()
  writes = 0
  unsubscribe = onApiWrite(() => (writes += 1))
})
afterEach(() => {
  unsubscribe()
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

describe('a request nobody answers (KAN-1719)', () => {
  it('a change ends after its limit as «may have been written», is given up, and marks what is in memory stale', async () => {
    server(NEVER)
    const request = watch(api.patch('/service-orders/1', { a: 1 }))
    await pass(REQUEST_LIMIT_MS - 1)
    expect(request.end).toBe('waiting')
    await pass(1)
    expect(request.end).toBeInstanceOf(NoAnswerError)
    expect(request.end).toMatchObject({ status: 0, code: 'no_answer', mayHaveWritten: true, details: null })
    expect(signal().aborted).toBe(true)
    expect(writes).toBe(1)
  })

  it('a reading ends too, and never as something that may have been saved', async () => {
    server(NEVER)
    const read = watch(api.get('/service-orders/1'))
    const askedByPost = watch(api.post('/standard-texts/preview', {}, undefined, { readOnly: true }))
    const signIn = watch(api.post('/auth/login', {}, undefined, { mayRepeat: true }))
    await pass(REQUEST_LIMIT_MS)
    for (const { end } of [read, askedByPost, signIn]) expect(end).toMatchObject({ code: 'no_answer', mayHaveWritten: false })
    expect(writes).toBe(1) // the sign-in, which is a write to the server
  })

  it('an answer that begins and breaks off ends as well: the limit is of silence, not of the headers', async () => {
    let end = () => {}
    server(async () => new Response(new ReadableStream({ start: (stream) => void (end = () => stream.close()) }), { status: 200 }))
    const request = watch(api.post('/service-orders', { a: 1 }))
    await pass(REQUEST_LIMIT_MS)
    expect(request.end).toMatchObject({ code: 'no_answer', mayHaveWritten: true })
    end()
    await pass(0)
    expect(writes).toBe(1)
  })

  it('a late answer changes nothing any more', async () => {
    let answer: (response: Response) => void = () => {}
    server(() => new Promise((resolve) => (answer = resolve)))
    const request = watch(api.post('/service-orders', { a: 1 }))
    await pass(REQUEST_LIMIT_MS)
    const ended = request.end
    answer(json({ id: 1 }))
    await pass(1_000)
    expect(request.end).toBe(ended)
    expect(writes).toBe(1)
    expect(vi.getTimerCount()).toBe(0)
  })

  it('an answer in time leaves no timer behind; a refusal stays the refusal it is', async () => {
    server(async () => json({ error: { code: 'conflict', message: 'x', details: { reason: 'r' } } }, 409))
    const refused = watch(api.post('/service-orders', {}))
    await pass(0)
    expect(refused.end).toMatchObject({ status: 409, details: { reason: 'r' } })
    expect(refused.end).not.toBeInstanceOf(NoAnswerError)
    expect(vi.getTimerCount()).toBe(0)
    expect(writes).toBe(0)
  })

  it('a connection that breaks: a change may have arrived, a reading is a failed reading; without a connection nothing was sent', async () => {
    server(async () => Promise.reject(new TypeError('Failed to fetch')))
    const change = watch(api.patch('/service-orders/1', {}))
    const read = watch(api.get('/service-orders/1'))
    await pass(0)
    expect(change.end).toMatchObject({ code: 'no_answer', mayHaveWritten: true })
    expect(read.end).toBeInstanceOf(TypeError)

    vi.stubGlobal('navigator', { onLine: false })
    const offline = watch(api.patch('/service-orders/1', {}))
    await pass(0)
    expect(offline.end).toBeInstanceOf(TypeError)
    expect(offline.end).not.toBeInstanceOf(ApiError)
  })

  it('a file on its way down takes as long as it takes while its parts arrive, and ends once they stop', async () => {
    let push: (part: string | null) => void = () => {}
    const body = () =>
      new ReadableStream<Uint8Array>({
        start: (stream) => void (push = (part) => (part === null ? stream.close() : stream.enqueue(new TextEncoder().encode(part)))),
      })
    server(async () => new Response(body(), { headers: { 'Content-Type': 'application/zip' } }))
    const made: Blob[] = []
    vi.stubGlobal('URL', Object.assign(URL, { createObjectURL: (blob: Blob) => `blob:${made.push(blob)}` }))

    const whole = watch(api.getBlobUrl('/dealerships/1/exports/2/download'))
    await pass(0)
    for (const part of ['ab', 'cd', 'ef']) {
      await pass(REQUEST_LIMIT_MS - 1_000)
      push(part)
    }
    push(null)
    await pass(0)
    expect(whole.end).toEqual({ value: 'blob:1' })
    expect(made[0].type).toBe('application/zip')
    expect(await made[0].text()).toBe('abcdef')

    const broken = watch(api.getBlobUrl('/dealerships/1/exports/2/download'))
    await pass(0)
    push('ab')
    await pass(REQUEST_LIMIT_MS)
    expect(broken.end).toMatchObject({ code: 'no_answer', mayHaveWritten: false })
  })

  it('an upload has the long limit, whatever its route', async () => {
    server(NEVER)
    const upload = watch(api.postBinary('/inventory/stock-items/1/images', new Blob(['x']), 'image/png'))
    await pass(LONG_LIMIT_MS - 1)
    expect(upload.end).toBe('waiting')
    await pass(1)
    expect(upload.end).toMatchObject({ code: 'no_answer', mayHaveWritten: true })
  })
})

describe('the limits, named in one place (`requestLimits.ts`)', () => {
  it('a route that waits for somebody else has the longer one, by its method and its whole path', () => {
    expect(limitOf('GET', '/service-orders/1')).toBe(REQUEST_LIMIT_MS)
    expect(limitOf('GET', '/catalogue/variants?brand=7&page=2')).toBe(PROVIDER_LIMIT_MS)
    expect(limitOf('GET', '/catalogue/variants/grid-schema')).toBe(REQUEST_LIMIT_MS)
    expect(limitOf('POST', '/sales/documents/8f/send')).toBe(PROVIDER_LIMIT_MS)
    expect(limitOf('GET', '/sales/documents/8f/send-options')).toBe(REQUEST_LIMIT_MS)
    expect(limitOf('GET', '/dealerships/1/users')).toBe(REQUEST_LIMIT_MS)
    expect(limitOf('POST', '/dealerships/1/users')).toBe(PROVIDER_LIMIT_MS)
    expect(limitOf('POST', '/integrations/connections/1/test')).toBe(LONG_LIMIT_MS)
  })

  it('the ordinary one is the time a dialog holds while it sends (ADR-466)', () => {
    const kit = readFileSync(new URL('../../../../packages/ui-kit/src/components/holdWhileSending.tsx', import.meta.url), 'utf8')
    expect(Number(/NO_ANSWER_AFTER_MS = ([\d_]+);/.exec(kit)?.[1].replaceAll('_', ''))).toBe(REQUEST_LIMIT_MS)
  })
})
