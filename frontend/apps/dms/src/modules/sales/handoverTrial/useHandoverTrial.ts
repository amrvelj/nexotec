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

/** How often an open page tries again while the server cannot be reached: a connection that has just
 * come back can stay unusable for minutes, and the browser says so only once. */
const RETRY_MS = 5000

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
 * sent by the button; by itself only when the connection was lost since it was saved, then until it
 * has arrived, or when the page was opened again — a sample saved with reception stays unsent, which is what the trial needs.
 */
export function useHandoverTrial() {
  const [samples, setSamples] = useState<KeptSample[] | null>(null)
  const [storage, setStorage] = useState<StorageFacts | null>(null)
  const [steps, setSteps] = useState<Steps>({})
  const [offlineReady, setOfflineReady] = useState<boolean | null>(null)
  const [submitting, setSubmitting] = useState(false)
  const [problem, setProblem] = useState<TrialProblem | null>(null)
  const [answersWaiting, setAnswersWaiting] = useState(false)
  const answersDue = useRef(false)
  const busy = useRef(false)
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
      busy.current = true
      setSubmitting(true)
      try {
        await run()
        return true
      } catch (error) {
        // An answer, even a refusal, means the server was reached: trying again would not help.
        if (error instanceof NoConnection) connectionLost.current = true
        else if (error instanceof ApiError) connectionLost.current = false
        setProblem(problemOf(error))
        return false
      } finally {
        busy.current = false
        setSubmitting(false)
      }
    })
    queue.current = done
    return done
  }, [])

  const noteAnswersDue = useCallback((due: boolean) => {
    answersDue.current = due
    setAnswersWaiting(due)
  }, [])

  /** The ticks alone, on the latest sample the server has, or for a phone that holds none. */
  const sendAnswers = useCallback(async (kept: KeptSample[]) => {
    const latest = kept.findLast(({ sent }) => sent) ?? null
    if (kept.length > 0 && !latest) return // They go with the sample.
    noteAnswersDue(true)
    const phone = { steps: await readSteps(), openings: openings.current }
    await sendReport(latest, latest?.id ?? emptyId.current, phone, latest?.sent ?? null)
    noteAnswersDue(false)
  }, [noteAnswersDue])

  const send = useCallback(
    (by: SentBy) =>
      enqueue(async () => {
        if (by !== 'button' && !navigator.onLine) throw new NoConnection('no connection')
        const kept = await keptSamples()
        const due = by === 'button' ? kept : kept.filter(({ sent }) => !sent)
        const phone = { steps: await readSteps(), openings: openings.current }
        for (const sample of due) {
          const sent = await sendSample(sample, phone, by, savedHere.current.has(sample.id))
          await markSent(sample, sent)
          await reread()
        }
        if (due.length > 0) noteAnswersDue(false)
        else if (by === 'button' || answersDue.current) await sendAnswers(kept)
        connectionLost.current = false
        setProblem(null)
      }),
    [enqueue, noteAnswersDue, reread, sendAnswers],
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
    const again = setInterval(() => {
      if (connectionLost.current && navigator.onLine && !busy.current && !ended.current) void send('online')
    }, RETRY_MS)
    window.addEventListener('online', online)
    window.addEventListener('offline', offline)
    document.addEventListener('visibilitychange', visible)
    return () => {
      gone = true
      clearInterval(again)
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
