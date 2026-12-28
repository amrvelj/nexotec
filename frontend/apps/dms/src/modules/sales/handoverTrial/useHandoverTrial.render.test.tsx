// @vitest-environment jsdom
import { Blob as NodeBlob } from 'node:buffer'
import { act, renderHook, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { HandoverTrialReport } from '../../../api/types'
import { installFakeBackend, status, type FakeBackend, type FakeHandler } from '../../../test/fakeBackend'
import type { Part, Sample, Steps } from './store'
import { hashOf } from './send'
import { useHandoverTrial } from './useHandoverTrial'

// KAN-1777 — what starts a sending, and that nothing is sent or counted twice. jsdom has no
// IndexedDB and no service worker: the phone's store is a map here; the real ones were driven in Chromium.
const phone = vi.hoisted(() => ({ samples: [] as Sample[], parts: [] as Part[], steps: {} as Steps }))
vi.mock('./offline', () => ({ keepPageForOffline: async () => true, forgetOfflinePage: async () => undefined }))
vi.mock('./store', async (original) => ({
  ...(await original<typeof import('./store')>()),
  saveSample: async (sample: Sample, parts: Part[]) => {
    phone.samples.push(sample)
    phone.parts.push(...parts)
  },
  keptSamples: async () =>
    phone.samples.map((s) => ({ ...s, parts: phone.parts.filter((p) => p.sampleId === s.id), damaged: [] })),
  markSent: async ({ id }: Sample, sent: Sample['sent']) => {
    phone.samples = phone.samples.map((s) => (s.id === id ? { ...s, sent } : s))
  },
  readSteps: async () => phone.steps,
  writeSteps: async (steps: Steps) => {
    phone.steps = steps
  },
  deleteDatabase: async () => {
    phone.samples = []
  },
  noteOpening: async () => ['2026-12-27T20:00:00Z'],
}))

const image = () => new NodeBlob(['picture'], { type: 'image/png' }) as unknown as Blob
const reports = (backend: FakeBackend) =>
  backend.callsTo(/\/handover-trial\/samples$/, 'POST').map(({ body }) => body as { id: string; report: HandoverTrialReport })
const pieces = (backend: FakeBackend) => backend.callsTo(/\/pieces\//, 'POST')
const pieceKeys = (backend: FakeBackend) => pieces(backend).map(({ headers }) => headers.get('Idempotency-Key'))

/** The server's side: a piece arrives once per name, whatever the number of requests. */
function server(refuse: FakeHandler = () => undefined): FakeBackend {
  const received = new Set<string>()
  return installFakeBackend([
    {
      method: 'POST',
      match: /\/pieces\//,
      handler: (request) => {
        const refusal = refuse(request)
        if (!refusal) received.add(request.pathname.split('/').pop() ?? '')
        return refusal ?? {}
      },
    },
    {
      method: 'POST',
      match: /\/handover-trial\/samples$/,
      handler: async () => ({
        receivedAt: received.size > 0 ? '2026-12-27T20:05:00Z' : null,
        pieceCount: received.size,
        hash: await hashOf(phone.parts.filter(({ name }) => received.has(`${name}.0`))),
        sampleCount: 1,
      }),
    },
  ])
}

async function opened() {
  const { result } = renderHook(() => useHandoverTrial())
  await waitFor(() => expect(result.current.samples).not.toBeNull())
  await waitFor(() => expect(result.current.submitting).toBe(false))
  return result
}

// With a clock of its own a test says when time passes. Reading an answer and hashing take real time:
// `until` lets that happen while the clock stands still, or a loaded machine would run into the limits.
const ownClock = () => void vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval'] })
const pass = (ms: number) => act(async () => void (await vi.advanceTimersByTimeAsync(ms)))
async function until(done: () => boolean) {
  while (!done()) await act(() => new Promise<void>((resolve) => void setImmediate(resolve)))
}

describe('the handover trial on the phone', () => {
  beforeEach(() => {
    Object.assign(phone, { samples: [], parts: [], steps: {} })
  })
  afterEach(() => {
    vi.useRealTimers()
    vi.restoreAllMocks()
  })

  it('keeps a sample saved with reception until the connection was lost and came back', async () => {
    const backend = server()
    const trial = await opened()
    await act(async () => expect(await trial.current.save([image(), image()], image(), image())).toBe(true))
    expect(trial.current.samples?.[0].parts.map(({ name }) => name)).toEqual([
      'entries', 'buyer-signature', 'seller-signature', 'photo-1', 'photo-2',
    ])
    expect(reports(backend)).toEqual([])

    act(() => void window.dispatchEvent(new Event('online')))
    await waitFor(() => expect(trial.current.samples?.[0].sent).toMatchObject({
      by: 'online', savedInThisLoad: true, hashesAgree: true, sampleCount: 1, receivedAt: '2026-12-27T20:05:00Z',
    }))
  })

  it('sends a sample again under the keys it was first sent with', async () => {
    const backend = server()
    const trial = await opened()
    await act(async () => void (await trial.current.save([image()], image(), image())))
    await act(async () => void (await Promise.all([trial.current.send('button'), trial.current.send('button')])))
    const keys = pieceKeys(backend)
    expect(keys).toHaveLength(8)
    expect(keys.slice(4)).toEqual(keys.slice(0, 4))
    expect(new Set(keys).size).toBe(4)
  })

  it('sends a piece under a new key when its first request still holds the old one', async () => {
    const refused = { error: { code: 'conflict', message: '', details: null } }
    const backend = server(({ headers }) =>
      headers.get('Idempotency-Key')?.endsWith(':photo-1.0') ? status(409, refused) : undefined,
    )
    const trial = await opened()
    await act(async () => void (await trial.current.save([image()], image(), image())))
    await act(async () => void (await trial.current.send('button')))
    expect(trial.current.samples?.[0].sent?.hashesAgree).toBe(true)
    const photoKeys = pieces(backend).filter(({ path }) => path.endsWith('photo-1.0')).map(({ headers }) => headers.get('Idempotency-Key'))
    expect(new Set(photoKeys).size).toBe(2)
  })

  it('sends what an earlier opening saved, and says the page was closed in between', async () => {
    const backend = server()
    phone.samples = [{ id: 'a', savedAt: '2026-12-19T08:00:00Z', persisted: true, sent: null }]
    phone.parts = [{ sampleId: 'a', name: 'entries', type: 'application/json', bytes: new ArrayBuffer(1), hashes: ['f'] }]
    const trial = await opened()
    await waitFor(() => expect(trial.current.samples?.[0].sent).toMatchObject({ by: 'start', savedInThisLoad: false }))
    expect(reports(backend).at(-1)?.report).toMatchObject({ savedAt: '2026-12-19T08:00:00Z', sentBy: 'start', persisted: true })
  })

  it('waits without asking the server while the browser says there is no connection', async () => {
    vi.spyOn(navigator, 'onLine', 'get').mockReturnValue(false)
    const backend = server()
    phone.samples = [{ id: 'a', savedAt: '2026-12-19T08:00:00Z', persisted: null, sent: null }]
    const trial = await opened()
    await waitFor(() => expect(trial.current.problem).toEqual({ kind: 'offline' }))
    expect(backend.calls).toEqual([])
    expect(trial.current.samples).toHaveLength(1)
  })

  it('reports the answers of a phone that lost its sample', async () => {
    const backend = server()
    const trial = await opened()
    await act(async () => void (await trial.current.answer('5', false)))
    expect(reports(backend)).toEqual([
      { id: expect.any(String), report: expect.objectContaining({ savedAt: null, sentBy: null, steps: { 5: false } }) },
    ])
  })

  it.each([
    ['hang', () => new Promise<Response>(() => {})],
    ['fail at once', () => Promise.reject(new TypeError('Failed to fetch'))],
    ['are cut off', () => Promise.resolve(new Response('{"received', { status: 200 }))],
  ])('sends by itself once requests get through, however long they %s, with no further event', async (_, unusable) => {
    ownClock()
    const backend = server()
    const answered = fetch
    let usable = false
    let tries = 0
    vi.stubGlobal('fetch', (...call: Parameters<typeof fetch>) => {
      if (usable) return answered(...call)
      tries++
      return unusable()
    })
    phone.samples = [{ id: 'a', savedAt: '2026-12-19T08:00:00Z', persisted: null, sent: null }]
    phone.parts = [{ sampleId: 'a', name: 'entries', type: 'application/json', bytes: new ArrayBuffer(1), hashes: ['f'] }]
    const { result: trial, unmount } = renderHook(() => useHandoverTrial())
    for (let n = 0; n < 18; n++) await pass(5_000)
    await until(() => trial.current.problem !== null)
    expect(tries).toBeGreaterThan(4)
    expect(trial.current.problem).toEqual({ kind: 'offline' })
    expect(trial.current.samples?.[0].sent).toBeNull()

    usable = true
    for (let n = 0; n < 4 && backend.calls.length === 0; n++) await pass(5_000)
    await until(() => !!trial.current.samples?.[0].sent && !trial.current.submitting)
    expect(trial.current.samples?.[0].sent).toMatchObject({ by: 'online', hashesAgree: true })
    expect(trial.current.problem).toBeNull()
    expect(pieces(backend)).toHaveLength(1)
    unmount()
  })

  it('does not ask again and again once the server has refused', async () => {
    ownClock()
    const refused = { error: { code: 'conflict', message: '', details: null } }
    const backend = installFakeBackend([{ method: 'POST', match: /\/samples$/, handler: () => status(409, refused) }])
    phone.samples = [{ id: 'a', savedAt: '2026-12-19T08:00:00Z', persisted: null, sent: null }]
    const { result: trial, unmount } = renderHook(() => useHandoverTrial())
    await until(() => trial.current.problem !== null)
    for (let n = 0; n < 6; n++) await pass(5_000)
    expect(reports(backend)).toHaveLength(1)
    expect(trial.current.problem).toEqual({ kind: 'refused', status: 409 })
    unmount()
  })

  it('never shows a mistake of its own as a missing connection', async () => {
    installFakeBackend([
      { method: 'POST', match: /\/pieces\//, handler: () => ({}) },
      { method: 'POST', match: /\/samples$/, handler: () => ({ receivedAt: null, pieceCount: 0, hash: '', sampleCount: 1 }) },
    ])
    const trial = await opened()
    await act(async () => void (await trial.current.save([image()], image(), image())))
    await act(async () => void (await trial.current.send('button')))
    expect(trial.current.problem).toMatchObject({ kind: 'fault' })
  })

  it('shows a tick at once, and does nothing more after the end of the trial', async () => {
    const backend = server()
    const trial = await opened()
    act(() => void trial.current.answer('1', true))
    expect(trial.current.steps).toEqual({ 1: true })
    await waitFor(() => expect(reports(backend)).toHaveLength(1))
    await act(async () => expect(await trial.current.end()).toBe(true))
    phone.samples = [{ id: 'a', savedAt: '2026-12-19T08:00:00Z', persisted: null, sent: null }]
    await act(async () => expect(await trial.current.send('online')).toBe(false))
    expect(reports(backend)).toHaveLength(1)
  })
})
