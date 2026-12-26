import type { ServiceOrderRead } from '../../api/types'

/** The step of slice 1's road an order is at: what the order page's one filled button runs. */
export type DueStep = 'addJob' | 'answer' | 'arrival' | 'closing' | 'handover' | 'carLeaves'

/**
 * KAN-1173 (Anto, 2026-12-19, option A): the order page's filled button is the step that is due,
 * worked out from the order's read alone — no request of its own. When two are due at once, the
 * earliest open step of the road wins; KAN-1266 (Anto, 22. and 24.12.2026): null, no button, while
 * nothing is due at the desk, never a disabled one.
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
 *    without a position can take an answer, check 150) — unless a group is accepted: one stopped
 *    with its hours billed takes no answer any more, but is billed, so the road goes on;
 * 2. «Fahrzeug ist da» before the car was received — the order has no stay yet. A car that came
 *    and left (an order taken back from «Rechnungsbereit» after the handover, KAN-964) was
 *    received: the server's review counts any stay (`_car_not_received`), so the road goes on;
 * 3. none while the work runs (`workRuns`): the workshop's turn;
 * 4. «Abschluss» once the work is done: the page with the quality check, the time to bill and
 *    «Rechnungsbereit» (KAN-1266) — never held back by a stop (KAN-847): that page says what holds it;
 * 5. «Fahrzeug übergeben» once the order is ready for billing (KAN-817), none once the car left: the
 *    road has ended (KAN-1333), and the row menu keeps the entry with its reason.
 *
 * A cancelled order has none, except «Fahrzeug geht: festhalten» while its car is still here. The
 * step that loses stays where it is (section, outlined button, overflow); the rules of each step
 * are the server's.
 */
export function dueStep(order: ServiceOrderRead): DueStep | null {
  if (order.state === 'cancelled') return order.carStillHere ? 'carLeaves' : null
  if (order.state === 'ready_for_billing') return carIsHere(order) ? 'handover' : null
  if (!order.hasAnswerableJob && !hasAcceptedJob(order)) return 'addJob'
  if (answerOpen(order)) return 'answer'
  if (!order.stay) return 'arrival'
  if (workRuns(order)) return null
  return 'closing'
}

/** A stop «hours billed» keeps the group accepted: it counts here too, as in the server's
 *  «Keine Gruppe ist angenommen» (`billing.py`, `answers.py`). */
function hasAcceptedJob(order: ServiceOrderRead): boolean {
  return order.jobs.some((job) => job.answerState === 'accepted')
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
  if (hasAcceptedJob(order)) return false
  return order.jobs.some((job) => !job.stopped && job.answerState === 'draft')
}

/** The labour the server counts for «work done» (`workshop_status.counted_labour_of`): of the
 *  groups accepted and not stopped. */
export function countedLabour(order: ServiceOrderRead) {
  return order.jobs
    .filter((job) => job.answerState === 'accepted' && !job.stopped)
    .flatMap((job) => job.positions.filter((position) => position.kind === 'labour_fixed' || position.kind === 'labour_time'))
}

/**
 * KAN-1266: the work is not done yet — labour open, a clock running, or a failed check that sends
 * the car back to it: the server's `service_order_check_work_not_done`. That refusal alone does not
 * decide: an order without counted labour reads it too, and nothing on it is left to do.
 */
export function workRuns(order: ServiceOrderRead): boolean {
  if (order.qualityCheckRefusal !== 'service_order_check_work_not_done') return false
  return order.workshopStatus === 'in_work' || countedLabour(order).length > 0
}

/** The car is here: its stay is running (check 23). */
export function carIsHere(order: ServiceOrderRead): boolean {
  return Boolean(order.stay && !order.stay.departedAt)
}
