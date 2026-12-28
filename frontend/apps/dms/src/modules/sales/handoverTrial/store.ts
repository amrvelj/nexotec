// KAN-1777 — the trial's own IndexedDB on the phone: samples, their parts as bytes (never a File,
// which only points at the camera's file) and notes. Removed with the trial.
import type { HandoverTrialReport } from '../../../api/types'

const DATABASE = 'nexotec-handover-trial'
const STORES = ['samples', 'parts', 'notes'] as const

export type SentBy = NonNullable<HandoverTrialReport['sentBy']>
export type PartName = HandoverTrialReport['damagedParts'][number]
export type Steps = HandoverTrialReport['steps']

export interface SentSample {
  by: SentBy
  savedInThisLoad: boolean
  receivedAt: string
  hashesAgree: boolean
  sampleCount: number
}

export interface Sample {
  id: string
  savedAt: string
  /** Whether the browser granted lasting storage; null when it does not say. */
  persisted: boolean | null
  sent: SentSample | null
}

export interface Part {
  sampleId: string
  name: PartName
  type: string
  bytes: ArrayBuffer
  /** Of each piece, taken when the part was saved. */
  hashes: string[]
}

export interface KeptSample extends Sample {
  parts: Part[]
  /** Parts whose bytes, read back now, no longer have the hashes taken when they were saved. */
  damaged: PartName[]
}

export async function sha256(data: BufferSource): Promise<string> {
  const digest = new Uint8Array(await crypto.subtle.digest('SHA-256', data))
  return [...digest].map((byte) => byte.toString(16).padStart(2, '0')).join('')
}

const PIECE_BYTES = 1024 * 1024
/** The most a part may have: ten pieces, `PIECE_PATTERN` on the server. */
export const MAX_PART_BYTES = 10 * PIECE_BYTES

/** A part travels in pieces of 1 MB; a large body sent whole costs the server many times its size. */
export const piecesOf = (bytes: ArrayBuffer): ArrayBuffer[] =>
  Array.from({ length: Math.ceil(bytes.byteLength / PIECE_BYTES) }, (_, n) =>
    bytes.slice(n * PIECE_BYTES, (n + 1) * PIECE_BYTES),
  )

export const hashesOf = (bytes: ArrayBuffer): Promise<string[]> => Promise.all(piecesOf(bytes).map(sha256))

function open(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const request = indexedDB.open(DATABASE, 1)
    request.onupgradeneeded = () => {
      request.result.createObjectStore('samples', { keyPath: 'id' })
      request.result.createObjectStore('parts', { keyPath: ['sampleId', 'name'] })
      request.result.createObjectStore('notes')
    }
    request.onsuccess = () => resolve(request.result)
    request.onerror = () => reject(request.error)
  })
}

/** Resolves only once the browser says the whole transaction is written («strict»: to the disk). */
async function transact<T>(mode: IDBTransactionMode, run: (tx: IDBTransaction) => IDBRequest<T>): Promise<T> {
  const db = await open()
  try {
    return await new Promise<T>((resolve, reject) => {
      const tx = db.transaction([...STORES], mode, { durability: 'strict' })
      const request = run(tx)
      tx.oncomplete = () => resolve(request.result)
      tx.onabort = () => reject(tx.error ?? new DOMException('The transaction was aborted.', 'AbortError'))
    })
  } finally {
    db.close()
  }
}

export const saveSample = (sample: Sample, parts: Part[]) =>
  transact('readwrite', (tx) => {
    for (const part of parts) tx.objectStore('parts').put(part)
    return tx.objectStore('samples').put(sample)
  })

export async function keptSamples(): Promise<KeptSample[]> {
  const samples = await transact<Sample[]>('readonly', (tx) => tx.objectStore('samples').getAll())
  const parts = await transact<Part[]>('readonly', (tx) => tx.objectStore('parts').getAll())
  const intact = await Promise.all(parts.map(async (part) => (await hashesOf(part.bytes)).join() === part.hashes.join()))
  const damaged = new Set(parts.filter((_, index) => !intact[index]))
  return samples
    .map(({ id, savedAt, persisted, sent }) => {
      const own = parts.filter(({ sampleId }) => sampleId === id)
      return { id, savedAt, persisted, sent, parts: own, damaged: own.filter((p) => damaged.has(p)).map((p) => p.name) }
    })
    .sort((a, b) => a.savedAt.localeCompare(b.savedAt))
}

export const markSent = ({ id, savedAt, persisted }: Sample, sent: SentSample) =>
  transact('readwrite', (tx) => tx.objectStore('samples').put({ id, savedAt, persisted, sent }))

export const readSteps = async () =>
  (await transact<Steps | undefined>('readonly', (tx) => tx.objectStore('notes').get('steps'))) ?? {}
export const writeSteps = (steps: Steps) => transact('readwrite', (tx) => tx.objectStore('notes').put(steps, 'steps'))

/** Notes that the page was opened now; answers the latest thirty openings. */
export async function noteOpening(): Promise<string[]> {
  const before = await transact<string[] | undefined>('readonly', (tx) => tx.objectStore('notes').get('openings'))
  const openings = [...(before ?? []), new Date().toISOString()].slice(-30)
  await transact('readwrite', (tx) => tx.objectStore('notes').put(openings, 'openings'))
  return openings
}

export function deleteDatabase(): Promise<void> {
  return new Promise((resolve, reject) => {
    const request = indexedDB.deleteDatabase(DATABASE)
    request.onsuccess = () => resolve()
    request.onerror = () => reject(request.error)
  })
}
