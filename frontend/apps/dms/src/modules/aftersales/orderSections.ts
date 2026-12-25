import type { ServiceOrderRead } from '../../api/types'
import { clockDateTime } from './phone/workshopTime'
import { partLines } from './components/order-detail/PartsTab'
import { countedLabour, dueStep, workRuns, type DueStep } from './serviceOrderDueStep'

/** The sections of the order page, in the order the tabs had (KAN-1266). The names are the `?tab=`
 *  of the former tabs, so an old link opens the page at its section. */
export const ORDER_SECTIONS = ['positions', 'parts', 'overview', 'planning', 'reception', 'work', 'billing'] as const
export type OrderSectionId = (typeof ORDER_SECTIONS)[number]

export function isOrderSection(value: string | null): value is OrderSectionId {
  return ORDER_SECTIONS.includes(value as OrderSectionId)
}

const SECTION_OF: Record<DueStep, OrderSectionId> = {
  addJob: 'positions',
  answer: 'positions',
  arrival: 'reception',
  qualityCheck: 'work',
  readyForBilling: 'billing',
  handover: 'reception',
  carLeaves: 'reception',
}

/** The section the next step belongs to: open on the page beside the positions. While the work runs
 *  that is «Arbeit & Zeit», though the header has no button then; null once nothing is left to do. */
export function dueSection(order: ServiceOrderRead): OrderSectionId | null {
  const step = dueStep(order)
  if (step) return SECTION_OF[step]
  return workRuns(order) ? 'work' : null
}

type Translate = (key: string, options?: Record<string, unknown>) => string

/** Where a section stands, in one line, for the title of a folded one — from the order's read, so a
 *  folded section asks the server nothing. */
export function sectionState(t: Translate, order: ServiceOrderRead, section: OrderSectionId): string {
  const line = (...parts: (string | null)[]) => parts.filter(Boolean).join(' · ')
  switch (section) {
    case 'positions':
      return ''
    case 'parts': {
      const count = partLines(order).length
      return count === 0 ? t('serviceOrderPage.sections.noParts') : t('serviceOrderPage.sections.parts', { count })
    }
    case 'overview':
      return line(
        t('serviceOrderPage.sections.invoiceTo', { name: order.invoiceRecipient.label }),
        order.vinMissing ? t('serviceOrders.vinMissing.badge') : null,
      )
    case 'planning': {
      const { planning } = order
      const count = planning.jobs.reduce((n, job) => n + job.bookings.filter((booking) => booking.status === 'booked').length, 0)
      return line(
        planning.noShow ? t('serviceOrder.noShow.badge') : null,
        count === 0 ? t('serviceOrderPage.sections.notPlanned') : t('serviceOrderPage.sections.planned', { count }),
        order.dropOffAt ? t('serviceOrderPage.sections.dropOff', { when: clockDateTime(order.dropOffAt) }) : null,
        planning.replanCount > 0 ? t('serviceOrder.planning.replan') : null,
      )
    }
    case 'reception': {
      const { stay } = order
      if (!stay) return t('serviceOrderPage.sections.notHere')
      return stay.departedAt
        ? t('serviceOrderPage.sections.left', { when: clockDateTime(stay.departedAt) })
        : t('serviceOrderPage.sections.here', { when: clockDateTime(stay.arrivedAt) })
    }
    case 'work': {
      const labour = countedLabour(order)
      const done = labour.filter((position) => position.state === 'done').length
      return line(
        labour.length === 0 ? t('serviceOrderPage.sections.noWork') : t('serviceOrderPage.sections.work', { done, count: labour.length }),
        order.qualityCheckFailed ? t('serviceOrders.qualityCheck.failed') : null,
      )
    }
    case 'billing':
      return order.readyForBillingAt
        ? t('serviceOrderPage.sections.ready', { when: clockDateTime(order.readyForBillingAt) })
        : t('serviceOrderPage.sections.notReady')
  }
}
