import type { ServiceOrderRead } from '../../api/types'

/** The step of slice 1's road an order is at: what the order page's one filled button runs. */
export type DueStep = 'addJob' | 'answer' | 'arrival' | 'qualityCheck' | 'readyForBilling' | 'handover'

/**
 * KAN-1173 (Anto, 2026-12-19, option A): the order page's filled button is the step that is due,
 * worked out from the order's read alone — no request of its own. When two are due at once, the
 * earliest open step of the road wins:
 *
 * 1. «Antwort erfassen» while any group waits for the customer's answer: the server's
 *    `waitingForAnswer` (a group in «Wartet auf Antwort»), and — KAN-1273 — while no group is
 *    accepted yet and a live group not stopped is still a draft (a new order): it has no answer,
 *    D8 takes one (`answers._ANSWERABLE`), and the server holds «Rechnungsbereit» for exactly that
 *    («Keine Gruppe ist angenommen», `billing.py`). A draft added once a group is accepted does not
 *    hold the road, as the server does not hold billing for it. The chip «Wartet auf Antwort»
 *    stays the server's and counts waiting groups only. Before it, an open order without a group
 *    that can take one leads with «Gruppe hinzufügen» — the server's `hasAnswerableJob`, which
 *    the row menu reads too (KAN-950, KAN-1136; D8 lists the groups not stopped, and a group
 *    without a position can take an answer, check 150);
 * 2. «Fahrzeug ist da» before the car was received — the order has no stay yet. A car that came
 *    and left (an order taken back from «Rechnungsbereit» after the handover, KAN-964) was
 *    received: the server's review counts any stay (`_car_not_received`), so the road goes on;
 * 3. «Qualitätskontrolle» when a check is due (the server's `qualityCheckRefusal` is none) — and,
 *    KAN-1258 (Anto, option A), while the work still runs (`service_order_check_work_not_done`)
 *    and a position counted for the check has «Prüfung nötig» (`checkWaitsForWork`): the
 *    check is the next step, so it leads, disabled by the page with the refusal's reason. The
 *    refusal alone does not decide — a text-only order reads work_not_done too;
 * 4. «Rechnungsbereit» — never held back by a stop (KAN-847): the server says what holds it; it
 *    leads once the check is not due (passed, not needed), and while the work runs with no
 *    position needing the check;
 * 5. «Fahrzeug übergeben» once the order is ready for billing (KAN-817).
 *
 * KAN-1333: once the car was handed over the road has ended — no step is due (`null`) and the header
 * carries no main button; the row menu keeps the entry with its reason.
 *
 * A cancelled order keeps «Antwort erfassen», disabled with the frozen reason. The step that
 * loses stays where it is (tab, outlined button, overflow); the rules of each step are the
 * server's.
 */
export function dueStep(order: ServiceOrderRead): DueStep | null {
  if (order.state === 'ready_for_billing') return order.workshopStatus === 'handed_over' ? null : 'handover'
  if (order.state === 'cancelled') return 'answer'
  if (!order.hasAnswerableJob) return 'addJob'
  if (answerOpen(order)) return 'answer'
  if (!order.stay) return 'arrival'
  if ((order.qualityCheckRefusal ?? null) === null) return 'qualityCheck'
  if (checkWaitsForWork(order)) return 'qualityCheck'
  return 'readyForBilling'
}

/**
 * KAN-1273: the customer's answer is the step that is due — a group waits for it (the server's
 * `waitingForAnswer`), or no live group is accepted yet and one not stopped is still a draft. The
 * second half mirrors the server's «Rechnungsbereit» hold «Keine Gruppe ist angenommen»; a draft
 * beside an accepted group is not held by the server and does not lead here either.
 * `order.jobs` holds the live groups only (removed ones are `removedJobs`).
 */
export function answerOpen(order: ServiceOrderRead): boolean {
  if (order.waitingForAnswer) return true
  // Accepted counts stopped groups too: a stop «hours billed» keeps the group accepted, and the
  // server's hold counts every live group (`billing.py`, `answers.py`).
  if (order.jobs.some((job) => job.answerState === 'accepted')) return false
  return order.jobs.some((job) => !job.stopped && job.answerState === 'draft')
}

/**
 * KAN-1258: the work still runs (the server's `service_order_check_work_not_done`) and a position
 * needs the check once it is done — the order page shows «Qualitätskontrolle» disabled with that
 * reason. The positions counted are the server's counted labour (`workshop_status.counted_labour_of`):
 * those of a group accepted and not stopped; «Prüfung nötig» sits on labour only.
 */
export function checkWaitsForWork(order: ServiceOrderRead): boolean {
  if (order.qualityCheckRefusal !== 'service_order_check_work_not_done') return false
  return order.jobs.some(
    (job) => job.answerState === 'accepted' && !job.stopped && job.positions.some((position) => position.checkNeeded),
  )
}

/** The car is here: its stay is running (check 23). */
export function carIsHere(order: ServiceOrderRead): boolean {
  return Boolean(order.stay && !order.stay.departedAt)
}
