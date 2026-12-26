import { Ban, CalendarPlus, Car, CarFront, ExternalLink, History, KeyRound, ReceiptText, UserCheck, UserX } from 'lucide-react'
import type { RowMenuGroups } from '@nexotec/ui-kit'
import type { NoShowMenuRefusal, ServiceOrderState, WorkshopStatus } from '../../../api/types'
import { OPEN_STATES } from '../serviceOrderOptions'

type Translate = (key: string, options?: Record<string, unknown>) => string

interface RowMenuOrder {
  state: ServiceOrderState
  /** None: a cancelled order whose car never came (KAN-950). */
  workshopStatus?: WorkshopStatus | null
  /** KAN-812: why «Nicht erschienen» cannot be marked now (the server's, on the list and the order page), or null. */
  noShowRefusal?: NoShowMenuRefusal | null
  /** KAN-817 (check 41): a cancelled order whose car is still here — «Fahrzeug geht: festhalten». */
  carStillHere?: boolean
  /** KAN-1136: the server's — a group can take an answer (a live group not stopped, check 150). */
  hasAnswerableJob: boolean
}

/**
 * KAN-865: every reason the server can disable «Nicht erschienen» with, each translated under
 * `serviceOrder.noShow.refusal.<reason>`. A `Record` over the API's enum: a reason the server
 * adds fails the build here until it is listed, and `noShowRefusalKeys.test.ts` holds each to its
 * bundle key in the four languages.
 */
export const NO_SHOW_REFUSAL_KEYS: Record<NoShowMenuRefusal, string> = {
  service_order_no_show_no_appointment: 'serviceOrder.noShow.refusal.service_order_no_show_no_appointment',
  service_order_no_show_too_early: 'serviceOrder.noShow.refusal.service_order_no_show_too_early',
  service_order_no_show_car_here: 'serviceOrder.noShow.refusal.service_order_no_show_car_here',
  service_order_no_show_already_marked: 'serviceOrder.noShow.refusal.service_order_no_show_already_marked',
  service_order_frozen: 'serviceOrder.noShow.refusal.service_order_frozen',
}

// KAN-813: the car is in the house while its stay runs — «Fahrzeug ist da» would receive it twice.
const CAR_HERE: ReadonlySet<WorkshopStatus> = new Set(['car_here', 'in_work', 'work_done', 'checked', 'ready_for_pickup'])

export interface ServiceOrderRowMenuHandlers {
  onOpen?: () => void
  /** KAN-1266: «Verlauf», over the order page; every reader of the order has it. */
  onHistory?: () => void
  /** KAN-1266: «Abschluss» — in every state: it also keeps the package's versions and the checks. */
  onClosing?: () => void
  /** D8 «Antwort erfassen» (KAN-811). Omitted when the role may not write `service_orders`. */
  onRecordAnswer?: () => void
  /** D14 «Fahrzeug ist da» (KAN-813). Omitted when the role may not write `service_orders`. */
  onArrive?: () => void
  /** KAN-812: PL3, the order page's section «Planung», where the order's work and times are planned. */
  onPlan?: () => void
  /** KAN-812: D16 «Nicht erschienen» (decision 323). Omitted when the role may not write `service_orders`. */
  onNoShow?: () => void
  /** KAN-817: D12 «Fahrzeug übergeben». Omitted when the role may not write `service_orders`. */
  onHandOver?: () => void
  /** KAN-817: «Fahrzeug geht: festhalten», offered for a cancelled order whose car is still here. */
  onCarLeaves?: () => void
  /** Omitted when the role may not write `service_orders`: the action is hidden (ADR-104). */
  onCancel?: () => void
}

/**
 * ADR-061 — the workshop order's row menu, the one definition the list's
 * rows and the order page's overflow both render. In this slice it carries
 * «Öffnen», «Verlauf» and «Abschluss» (KAN-1266), «Antwort erfassen» (KAN-811), «Fahrzeug ist da» (KAN-813), «Einplanen» and «Nicht erschienen»
 * (KAN-812; disabled with the server's reason), «Fahrzeug übergeben» and, for a cancelled order whose car is
 * still here, «Fahrzeug geht: festhalten» (KAN-817) and
 * «Auftrag stornieren» (the menu entries from «An Kunden senden» down are
 * later tickets). Cancelling is open in «Entwurf» and
 * «Angenommen» (table 3.1); in another state the entry is disabled with its
 * reason. A clock that has run is the server's refusal, said in one sentence.
 */
export function buildServiceOrderRowMenu(t: Translate, order: RowMenuOrder, handlers: ServiceOrderRowMenuHandlers): RowMenuGroups {
  const groups: RowMenuGroups = {}
  const navigate = []
  if (handlers.onOpen) navigate.push({ label: t('serviceOrder.actions.open'), icon: <ExternalLink size={16} />, onClick: handlers.onOpen })
  if (handlers.onHistory) navigate.push({ label: t('serviceOrder.history.title'), icon: <History size={16} />, onClick: handlers.onHistory })
  if (handlers.onClosing) navigate.push({ label: t('serviceOrderClosing.title'), icon: <ReceiptText size={16} />, onClick: handlers.onClosing })
  if (navigate.length) groups.navigate = navigate
  const open = OPEN_STATES.has(order.state)
  const edit = []
  if (handlers.onRecordAnswer) {
    // KAN-1136 (ADR-061): with no group that can take an answer, D8 would open on «Keine Gruppe kann
    // eine Antwort erhalten» — the entry is disabled with that reason instead.
    const reason = !open
      ? t('serviceOrder.actions.frozen')
      : order.hasAnswerableJob
        ? undefined
        : t('serviceOrder.answer.noJobs')
    edit.push({
      label: t('serviceOrder.actions.recordAnswer'),
      icon: <UserCheck size={16} />,
      onClick: handlers.onRecordAnswer,
      disabled: reason !== undefined,
      disabledReason: reason,
    })
  }
  if (handlers.onPlan) {
    edit.push({
      label: t('serviceOrder.actions.plan'),
      icon: <CalendarPlus size={16} />,
      onClick: handlers.onPlan,
      disabled: !open,
      disabledReason: open ? undefined : t('serviceOrder.actions.frozen'),
    })
  }
  if (handlers.onArrive) {
    const here = !!order.workshopStatus && CAR_HERE.has(order.workshopStatus)
    const reason = !open ? t('serviceOrder.actions.frozen') : here ? t('serviceOrder.arrival.alreadyHere') : undefined
    edit.push({
      label: t('serviceOrder.arrival.title'),
      icon: <Car size={16} />,
      onClick: handlers.onArrive,
      disabled: reason !== undefined,
      disabledReason: reason,
    })
  }
  if (handlers.onNoShow) {
    // Check 21: offered once the drop-off time has passed, only then — the reason is the server's.
    const refusal = order.noShowRefusal ?? null
    edit.push({
      label: t('serviceOrder.noShow.action'),
      icon: <UserX size={16} />,
      onClick: handlers.onNoShow,
      disabled: refusal !== null,
      disabledReason: refusal ? t(NO_SHOW_REFUSAL_KEYS[refusal]) : undefined,
    })
  }
  if (handlers.onHandOver && order.state !== 'cancelled') {
    // KAN-817 (check 39): the car of an order ready for billing, while it is here; the server
    // also waits for every other order of its stay and says which.
    const here = !!order.workshopStatus && CAR_HERE.has(order.workshopStatus)
    const reason =
      order.workshopStatus === 'handed_over'
        ? t('serviceOrder.handover.alreadyLeft')
        : order.state !== 'ready_for_billing'
          ? t('serviceOrder.handover.notReady')
          : !here
            ? t('serviceOrder.reception.notHere')
            : undefined
    edit.push({
      label: t('serviceOrder.handover.title'),
      icon: <KeyRound size={16} />,
      onClick: handlers.onHandOver,
      disabled: reason !== undefined,
      disabledReason: reason,
    })
  }
  if (handlers.onCarLeaves && order.carStillHere) {
    edit.push({ label: t('serviceOrder.carLeaves.action'), icon: <CarFront size={16} />, onClick: handlers.onCarLeaves })
  }
  if (edit.length) groups.edit = edit
  if (handlers.onCancel) {
    const open = OPEN_STATES.has(order.state)
    groups.destructive = [
      {
        label: t('serviceOrder.actions.cancel'),
        icon: <Ban size={16} />,
        onClick: handlers.onCancel,
        disabled: !open,
        disabledReason: open ? undefined : t(`serviceOrder.actions.cancelNotInState.${order.state}`),
      },
    ]
  }
  return groups
}
