import { useCallback, useEffect, useRef, useState } from 'react'
import { ApiError } from '../../../api/client'
import { forgetOfflinePage, keepPageForOffline } from './offline'
import { NoConnection, sampleParts, sendReport, sendSample } from './send'
import {
  deleteDatabase, keptSamples, markSent, noteOpening, readSteps, saveSample, writeSteps,
  type KeptSample, type SentBy, type Steps,
} from './store'

export type TrialProblem =
  | { kind: 'offline' }
  | { kind: 'signedOut' }
  | { kind: 'refused'; status: number }
  | { kind: 'storage'; name: string }
  /** The page's own mistake: no result of the trial, and never shown as one. */
  | { kind: 'fault'; name: string }

export interface StorageFacts {
  used?: number
  available?: number
  /** Null when the browser does not say. */
  lasting: boolean | null
}

function problemOf(error: unknown): TrialProblem {
  if (error instanceof ApiError) return error.status === 401 ? { kind: 'signedOut' } : { kind: 'refused', status: error.status }
  if (error instanceof NoConnection) return { kind: 'offline' }
  if (error instanceof DOMException) return { kind: 'storage', name: error.name }
  return { kind: 'fault', name: String(error) }
}

const wait = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms))

/** What starts by itself waits while the browser says there is no connection, and tries three times:
 * one that has just come back is often not usable yet. */
async function patiently<T>(by: SentBy, run: () => Promise<T>): Promise<T> {
  if (by !== 'button' && !navigator.onLine) throw new NoConnection('no connection')
  for (const pause of by === 'button' ? [] : [2000, 5000]) {
    try {
      return await run()
    } catch (error) {
      if (!(error instanceof NoConnection)) throw error
      await wait(pause)
    }
  }
  return run()
}

async function storageFacts(): Promise<StorageFacts> {
  const { usage, quota } = (await navigator.storage?.estimate?.()) ?? {}
  return {
    used: usage,
    available: quota === undefined ? undefined : quota - (usage ?? 0),
    lasting: (await navigator.storage?.persisted?.()) ?? null,
  }
}

/**
 * The state of the handover trial (KAN-1777): what this phone keeps, and what sends it. A sample is
 * sent by the button; by itself only when the connection was lost since it was saved or the page was
 * opened again — a sample saved with reception stays unsent, which is what the trial needs.
 */
export function useHandoverTrial() {
  const [samples, setSamples] = useState<KeptSample[] | null>(null)
  const [storage, setStorage] = useState<StorageFacts | null>(null)
  const [steps, setSteps] = useState<Steps>({})
  const [offlineReady, setOfflineReady] = useState<boolean | null>(null)
  const [submitting, setSubmitting] = useState(false)
  const [problem, setProblem] = useState<TrialProblem | null>(null)
  const [answersWaiting, setAnswersWaiting] = useState(false)
  const openings = useRef<string[]>([])
  const savedHere = useRef(new Set<string>())
  const connectionLost = useRef(!navigator.onLine)
  // A phone whose sample is gone reports under an id of its own.
  const emptyId = useRef(crypto.randomUUID())
  // One thing at a time: a second press, an event or an answer waits for what is on its way.
  const queue = useRef<Promise<unknown>>(Promise.resolve())
  const ended = useRef(false)

  const reread = useCallback(async () => {
    const kept = await keptSamples()
    setSamples(kept)
    setStorage(await storageFacts())
    return kept
  }, [])

  /** Answers whether `run` went through; if not, `problem` says why. */
  const enqueue = useCallback((run: () => Promise<void>): Promise<boolean> => {
    const done = queue.current.then(async () => {
      // After «Test beenden» nothing may open the store again: that alone would create it anew.
      if (ended.current) return false
      setSubmitting(true)
      try {
        await run()
        return true
      } catch (error) {
        const found = problemOf(error)
        if (found.kind === 'offline') connectionLost.current = true
        setProblem(found)
        return false
      } finally {
        setSubmitting(false)
      }
    })
    queue.current = done
    return done
  }, [])

  /** The ticks alone, on the latest sample the server has, or for a phone that holds none. */
  const sendAnswers = useCallback(async (kept: KeptSample[]) => {
    const latest = kept.findLast(({ sent }) => sent) ?? null
    if (kept.length > 0 && !latest) return // They go with the sample.
    setAnswersWaiting(true)
    const phone = { steps: await readSteps(), openings: openings.current }
    await sendReport(latest, latest?.id ?? emptyId.current, phone, latest?.sent ?? null)
    setAnswersWaiting(false)
  }, [])

  const send = useCallback(
    (by: SentBy) =>
      enqueue(async () => {
        const kept = await keptSamples()
        const due = by === 'button' ? kept : kept.filter(({ sent }) => !sent)
        const phone = { steps: await readSteps(), openings: openings.current }
        for (const sample of due) {
          const sent = await patiently(by, () => sendSample(sample, phone, by, savedHere.current.has(sample.id)))
          await markSent(sample, sent)
          await reread()
        }
        connectionLost.current = false
        if (due.length > 0) setAnswersWaiting(false)
        else if (by === 'button') await sendAnswers(kept)
        else return
        setProblem(null)
      }),
    [enqueue, reread, sendAnswers],
  )

  useEffect(() => {
    let gone = false
    void enqueue(async () => {
      openings.current = await noteOpening()
      setSteps(await readSteps())
      await reread()
      if (!gone) void send('start')
    })
    void keepPageForOffline().then(setOfflineReady, () => setOfflineReady(false))
    const online = () => void send('online')
    const offline = () => {
      connectionLost.current = true
    }
    const visible = () => {
      if (document.visibilityState === 'visible' && connectionLost.current) void send('visible')
    }
    window.addEventListener('online', online)
    window.addEventListener('offline', offline)
    document.addEventListener('visibilitychange', visible)
    return () => {
      gone = true
      window.removeEventListener('online', online)
      window.removeEventListener('offline', offline)
      document.removeEventListener('visibilitychange', visible)
    }
  }, [enqueue, reread, send])

  const save = (photos: Blob[], buyer: Blob, seller: Blob) =>
    enqueue(async () => {
      const persisted = (await navigator.storage?.persist?.()) ?? null
      const id = crypto.randomUUID()
      const parts = await sampleParts(id, photos, buyer, seller)
      await saveSample({ id, savedAt: new Date().toISOString(), persisted, sent: null }, parts)
      savedHere.current.add(id)
      await reread()
      setProblem(null)
    })

  const answer = (step: string, yes: boolean) => {
    const next = { ...steps, [step]: yes }
    setSteps(next)
    // Written at once: what is being sent must not hold it back.
    const written = writeSteps(next)
    return enqueue(async () => {
      await written
      await sendAnswers(await keptSamples())
    })
  }

  const end = () =>
    enqueue(async () => {
      await deleteDatabase()
      await forgetOfflinePage()
      ended.current = true
    })

  return { samples, storage, steps, offlineReady, submitting, problem, answersWaiting, save, send, answer, end }
}
