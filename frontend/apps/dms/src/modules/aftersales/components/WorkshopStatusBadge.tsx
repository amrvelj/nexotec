import { useTranslation } from 'react-i18next'
import { Badge, type BadgeTone } from '@nexotec/ui-kit'
import type { WorkshopStatus } from '../../../api/types'

const TONE: Record<WorkshopStatus, BadgeTone> = {
  not_planned: 'slate',
  planned: 'slate',
  car_here: 'informational',
  in_work: 'purple',
  work_done: 'warning',
  checked: 'success',
  ready_for_pickup: 'success',
  handed_over: 'slate',
}

/** Every workshop status, so a column can be sized for the longest one's words (KAN-1651). */
export const WORKSHOP_STATUSES = Object.keys(TONE) as WorkshopStatus[]

/** KAN-813 — the order's workshop status (section 3.9): worked out by the server, never set here. An order
 * may have none (KAN-950: cancelled, its car never came); the caller then shows no badge. A tab opened
 * before a deploy may read a status its version does not know: grey, never a page that breaks. */
export function WorkshopStatusBadge({ status }: { status: WorkshopStatus }) {
  const { t } = useTranslation()
  return (
    <Badge tone={TONE[status] ?? 'slate'} dot>
      {t(`serviceOrder.workshopStatus.${status}`)}
    </Badge>
  )
}
