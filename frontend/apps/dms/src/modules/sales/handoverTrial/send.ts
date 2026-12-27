// KAN-1777 — builds a sample and sends it, each piece under its own Idempotency-Key. Removed with the trial.
import { ApiError, api } from '../../../api/client'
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
  return api.post(PATH, { id, report }, { 'Idempotency-Key': crypto.randomUUID() })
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
        await api.postBinary(
          `${PATH}/${sample.id}/pieces/${name}`, new Blob([data]), 'application/octet-stream',
          { 'Idempotency-Key': `${sample.id}:${name}${round}` },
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
