import type { BillingFindingRead, BillingRead, ServiceOrderRead } from '../../../../api/types'

type Translate = (key: string, options?: Record<string, unknown>) => string

const CHECK_OPEN = 'service_order_billing_check_open'
const TIME_NOT_CHOSEN = 'service_order_billing_time_not_chosen'
const ABOVE_OFFERED = 'service_order_billing_counted_above_offered'

/** The parts of «Abschluss» something can still be open in. `order` is what only the order itself
 * can settle (the VIN, an answer, the work). */
export type ClosingPart = 'order' | 'times' | 'check'

export interface OpenPoint {
  part: ClosingPart
  words: string
}

/** The server's stops no card of «Abschluss» settles: they are listed with the way to the order. */
export function orderStops(billing: BillingRead): BillingFindingRead[] {
  return billing.stops.filter((stop) => stop.reason !== CHECK_OPEN && stop.reason !== TIME_NOT_CHOSEN)
}

export function checkIsOpen(billing: BillingRead): boolean {
  return billing.stops.some((stop) => stop.reason === CHECK_OPEN)
}

/** The labour positions whose counted time is above the offered one: said beside the time. */
export function positionsAboveOffered(billing: BillingRead): ReadonlySet<string> {
  return new Set(billing.warnings.filter((w) => w.reason === ABOVE_OFFERED).flatMap((w) => w.positionIds))
}

export function otherWarnings(billing: BillingRead): BillingFindingRead[] {
  return billing.warnings.filter((warning) => warning.reason !== ABOVE_OFFERED)
}

/**
 * KAN-1266 — what stands in the way of «Rechnungsbereit», in the words of the process bar: the
 * server's one review (`billing.stops`, KAN-816) and what this page holds unsaved — a time being
 * typed, a check result picked but not saved. No rule of its own.
 */
export function openPoints(
  t: Translate,
  order: ServiceOrderRead,
  billing: BillingRead,
  unsaved: { typed: ReadonlySet<string>; check: boolean },
): OpenPoint[] {
  const points: OpenPoint[] = orderStops(billing).map((stop) => ({ part: 'order', words: t(`serviceOrderClosing.stops.${stop.reason}`) }))
  const times = billing.times.filter((time) => !time.chosen || unsaved.typed.has(time.positionId)).length
  if (times > 0) points.push({ part: 'times', words: t('serviceOrderClosing.open.times', { count: times }) })
  const due = (order.qualityCheckRefusal ?? null) === null
  if (due && unsaved.check) points.push({ part: 'check', words: t('serviceOrderClosing.open.checkUnsaved') })
  else if (checkIsOpen(billing)) {
    points.push({ part: 'check', words: t(order.qualityCheckFailed && !due ? 'serviceOrderClosing.open.checkFailed' : 'serviceOrderClosing.open.check') })
  }
  return points
}
