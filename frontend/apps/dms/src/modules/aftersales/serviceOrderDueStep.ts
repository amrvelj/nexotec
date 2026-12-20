import type { ServiceOrderRead } from '../../api/types'

/** The step of slice 1's road an order is at: what the order page's one filled button runs. */
export type DueStep = 'addJob' | 'answer' | 'arrival' | 'qualityCheck' | 'readyForBilling' | 'handover'

/**
 * KAN-1173 (Anto, 2026-12-19, option A): the order page's filled button is the step that is due,
 * worked out from the order's read alone — no request of its own. When two are due at once, the
 * earliest open step of the road wins:
 *
 * 1. «Antwort erfassen» while any group waits for the customer's answer (`waitingForAnswer`);
 *    an open order without a group that can take one leads with «Gruppe hinzufügen» (KAN-950);
 * 2. «Fahrzeug ist da» before the car is here;
 * 3. «Qualitätskontrolle» when a check is due (the server's `qualityCheckRefusal` is none);
 * 4. «Rechnungsbereit» — never held back by a stop (KAN-847): the server says what holds it;
 * 5. «Fahrzeug übergeben» once the order is ready for billing (KAN-817).
 *
 * A cancelled order keeps «Antwort erfassen», disabled with the frozen reason. The step that
 * loses stays where it is (tab, outlined button, overflow); the rules of each step are the
 * server's.
 */
export function dueStep(order: ServiceOrderRead): DueStep {
  if (order.state === 'ready_for_billing') return 'handover'
  if (order.state === 'cancelled') return 'answer'
  if (!order.hasAnswerableJob) return 'addJob'
  if (order.waitingForAnswer) return 'answer'
  if (!carIsHere(order)) return 'arrival'
  if ((order.qualityCheckRefusal ?? null) === null) return 'qualityCheck'
  return 'readyForBilling'
}

/** The car is here: its stay is running (check 23). */
export function carIsHere(order: ServiceOrderRead): boolean {
  return Boolean(order.stay && !order.stay.departedAt)
}
