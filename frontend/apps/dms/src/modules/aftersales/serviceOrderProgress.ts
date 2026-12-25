import type { ProgressStepState } from '@nexotec/ui-kit'
import type { ServiceOrderRead, WorkshopStatus } from '../../api/types'

/** The seven steps of the order's progress line, in the drawn order (KAN-1266, ADR-380 (9)). */
export const PROGRESS_STEPS = ['promised', 'planned', 'arrived', 'work', 'checked', 'ready', 'handedOver'] as const
export type ProgressStepId = (typeof PROGRESS_STEPS)[number]

export interface OrderProgress {
  steps: { id: ProgressStepId; state: ProgressStepState }[]
  /** The road ended early: the line is grey and carries this state's badge, with no current step. */
  ended: 'cancelled' | 'noShow' | null
}

const WORK_DONE: ReadonlySet<WorkshopStatus | null> = new Set(['work_done', 'checked', 'ready_for_pickup'])
const CHECKED: ReadonlySet<WorkshopStatus | null> = new Set(['checked', 'ready_for_pickup'])

/**
 * KAN-1266 (Anto, 22. and 23.12.2026): which steps of its road an order has reached, from the
 * order's read alone. ✓ means reached, the first step not reached is the current one, and each step
 * tells its own truth: it is reached when it really happened, even if an earlier one is open.
 *
 * - «Zugesagt»: the first accepted group.
 * - «Eingeplant»: the server's (`planning.planned`), the one rule of the status «Nicht eingeplant»
 *   (KAN-950: a booked «Annahme» or work; an «Abholung» alone does not count). Once the car came the
 *   status no longer says it; a walk-in nobody planned stays open here.
 * - «Fahrzeug ist da»: the car was received (any stay, as the server's billing review reads it).
 * - «In Arbeit»: the work is done; «Kontrolliert»: its check passed or no position needs one. Both
 *   are the server's (`qualityCheckRefusal`, the workshop status); a failed check opens «In Arbeit»
 *   again. An order ready for billing has both: the server lets none pass without them.
 * - «Rechnungsbereit»: the order's state. «Übergeben»: the car was handed over; an order ready for
 *   billing whose car left has the whole road behind it, planned or not.
 */
export function orderProgress(order: ServiceOrderRead): OrderProgress {
  const ready = order.state === 'ready_for_billing'
  // None: a cancelled order whose car never came (KAN-950).
  const status = order.workshopStatus ?? null
  const refusal = order.qualityCheckRefusal ?? null
  const checkSettled = refusal === 'service_order_check_passed_holds' || refusal === 'service_order_check_not_needed'
  const left = status === 'handed_over'
  const reached: Record<ProgressStepId, boolean> = {
    promised: order.jobs.some((job) => job.answerState === 'accepted'),
    planned: order.planning.planned,
    arrived: Boolean(order.stay),
    work: ready || checkSettled || refusal === null || WORK_DONE.has(status),
    checked: ready || checkSettled || CHECKED.has(status),
    ready,
    handedOver: left && order.stay?.departureKind !== 'cancelled_order',
  }
  const ended = order.state === 'cancelled' ? 'cancelled' : order.planning.noShow ? 'noShow' : null
  const complete = ready && reached.handedOver
  const current = ended || complete ? undefined : PROGRESS_STEPS.find((id) => !reached[id])
  return {
    steps: PROGRESS_STEPS.map((id) => ({ id, state: complete || reached[id] ? 'done' : id === current ? 'current' : 'open' })),
    ended,
  }
}
