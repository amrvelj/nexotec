// KAN-1777 — builds a sample and sends it, each piece under its own Idempotency-Key. Removed with the trial.
import { ApiError, NoAnswerError, api } from '../../../api/client'
import type { HandoverTrialReceipt, HandoverTrialReport } from '../../../api/types'
import {
  hashesOf, piecesOf, sha256, type KeptSample, type Part, type PartName, type SentBy, type SentSample, type Steps,
} from './store'

const PATH = '/sales/handover-trial/samples'

// Fixed text, no real data (the ticket): about as many entries as a handover has.
const ENTRIES = Array.from({ length: 40 }, (_, index) => ({
  entry: index + 1,
  text: `Muster ${index + 1}: Testeintrag ohne Personendaten, erfasst auf der Testseite.`,
}))

const encode = (value: unknown) => new TextEncoder().encode(JSON.stringify(value)).buffer as ArrayBuffer

export async function sampleParts(sampleId: string, photos: Blob[], buyer: Blob, seller: Blob): Promise<Part[]> {
  const part = async (name: PartName, type: string, bytes: ArrayBuffer): Promise<Part> => ({
    sampleId, name, type, bytes, hashes: await hashesOf(bytes),
  })
  return Promise.all([
    part('entries', 'application/json', encode(ENTRIES)),
    part('buyer-signature', buyer.type, await buyer.arrayBuffer()),
    part('seller-signature', seller.type, await seller.arrayBuffer()),
    ...photos.map(async (photo, index) =>
      part(`photo-${index + 1}` as PartName, photo.type, await photo.arrayBuffer()),
    ),
  ])
}

/** The server could not be reached, or did not answer in time. */
export class NoConnection extends Error {}

const REPORT_MS = 10_000
const PIECE_MS = 30_000

/** Gives up on a request that hangs, sooner than the client does (`requestLimits.ts`: 30 s, 5 min for a
 * file): right after the reception returns one can stay without an answer that long, and everything
 * else on the page waits for it. */
async function reach<T>(request: Promise<T>, ms: number): Promise<T> {
  let timer: ReturnType<typeof setTimeout> | undefined
  const late = new Promise<never>((_, reject) => {
    timer = setTimeout(() => reject(new NoConnection('no answer in time')), ms)
  })
  try {
    const answer = await Promise.race([request, late])
    // The client reads an answer that was cut off as null.
    if (!answer) throw new NoConnection('no whole answer')
    return answer
  } catch (error) {
    // A connection that is missing (`fetch`: a TypeError) or broke, or an answer from in front of the server.
    const unreachable = error instanceof TypeError || error instanceof NoAnswerError
      || (error instanceof ApiError && [502, 503, 504].includes(error.status))
    throw unreachable ? new NoConnection('no connection') : error
  } finally {
    clearTimeout(timer)
  }
}

/** The hash the server answers for a sample it holds in full: over the sorted «piece:sha256» lines. */
export function hashOf(parts: Part[]): Promise<string> {
  const lines = parts.flatMap(({ name, hashes }) => hashes.map((hash, n) => `${name}.${n}:${hash}`)).sort()
  return sha256(new TextEncoder().encode(lines.join('\n')))
}

export interface PhoneState {
  steps: Steps
  openings: string[]
}

/** The report of a sample, or of a phone that holds none any more. Always under a fresh key: its
 * receipt is what the server holds now, never a stored answer. */
export function sendReport(
  sample: KeptSample | null, id: string, phone: PhoneState, sent: Pick<SentSample, 'by' | 'savedInThisLoad'> | null,
): Promise<HandoverTrialReceipt> {
  const report: HandoverTrialReport = {
    browser: navigator.userAgent.slice(0, 400),
    installed: window.matchMedia('(display-mode: standalone)').matches,
    persisted: sample?.persisted ?? null,
    savedAt: sample?.savedAt ?? null,
    sentBy: sent?.by ?? null,
    savedInThisLoad: sent?.savedInThisLoad ?? false,
    openings: phone.openings,
    damagedParts: sample?.damaged ?? [],
    steps: phone.steps,
  }
  return reach(api.post(PATH, { id, report }, { 'Idempotency-Key': crypto.randomUUID() }), REPORT_MS)
}

export async function sendSample(
  sample: KeptSample, phone: PhoneState, by: SentBy, savedInThisLoad: boolean,
): Promise<SentSample> {
  // What started the first complete sending stays on record when the sample is sent again.
  const sent = { by: sample.sent?.by ?? by, savedInThisLoad: sample.sent?.savedInThisLoad ?? savedInThisLoad }
  await sendReport(sample, sample.id, phone, sent)
  const expected = await hashOf(sample.parts)
  // A second round under new keys: a request the phone lost midway can leave its key answering 409,
  // and a stored answer can outlive the row it speaks of.
  for (const round of ['', `:${crypto.randomUUID()}`]) {
    const pieces = sample.parts.flatMap(({ name, bytes }) =>
      piecesOf(bytes).map((data, n) => ({ name: `${name}.${n}`, data })),
    )
    for (const { name, data } of pieces) {
      try {
        await reach(
          api.postBinary(
            `${PATH}/${sample.id}/pieces/${name}`, new Blob([data]), 'application/octet-stream',
            { 'Idempotency-Key': `${sample.id}:${name}${round}` },
          ),
          PIECE_MS,
        )
      } catch (error) {
        if (!(error instanceof ApiError && error.status === 409)) throw error
      }
    }
    const receipt = await sendReport(sample, sample.id, phone, sent)
    if (receipt.receivedAt && (receipt.hash === expected || round)) {
      const { receivedAt, sampleCount } = receipt
      return { ...sent, receivedAt, sampleCount, hashesAgree: receipt.hash === expected }
    }
  }
  throw new Error('The server holds none of the pieces.')
}
