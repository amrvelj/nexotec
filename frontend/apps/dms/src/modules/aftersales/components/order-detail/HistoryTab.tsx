import { useMemo } from 'react'
import { Loader, Stack, Text } from '@mantine/core'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { slate } from '@nexotec/ui-kit'
import { api } from '../../../../api/client'
import type { LabourTimeUnit, ServiceOrderHistoryEntryRead, ServiceOrderHistoryRead } from '../../../../api/types'
import { toSwissLocale, type SupportedLanguage } from '../../../../i18n'
import { formatCurrencyChf, formatKilometres, formatNumber } from '../../../../shared/format'
import { clockDateTime } from '../../phone/workshopTime'
import { apiRefusalText } from '../../../../shared/apiRefusal'
import { wallClock, zurichDateTime } from '../../../planning'
import { formatLabourTime } from '../../serviceOrderOptions'
import { formatBillMinutes } from './billingTime'

type Translate = (key: string, options?: Record<string, unknown>) => string
type Snapshot = Record<string, unknown> | null

// Every action the order's service writes to its audit trail
// (app/aftersales/services/service_order.py, positions.py, answers.py, stays.py, appointment.py, clocks.py,
// clock_corrections.py, quality_checks.py, billing.py, departure.py, vin_arrival.py, vin_correction.py); another reads as `otherAction`.
const KNOWN_ACTIONS = new Set([
  'service_order_created',
  'service_order_cancelled',
  'service_order_parties_changed',
  // KAN-866: a leaver's open order handed to a colleague or to nobody.
  'service_order_advisor_handover',
  'service_order_job_added',
  'service_order_job_changed',
  'service_order_job_deleted',
  'service_order_job_accepted',
  // KAN-811 (answers.py): an answer recorded; an accepted job waiting again after its amount moved.
  'service_order_job_answered',
  'service_order_job_waits_again',
  // KAN-1005 PR-6 (additions.py): an «Ergänzung» opened; a changed line asked on it as a whole,
  // taken over on the yes, or withdrawn.
  'service_order_addition_opened',
  'service_order_change_asked',
  'service_order_change_taken',
  'service_order_change_withdrawn',
  // KAN-813 (stays.py, service_order.py): the car arrived; an order joined the running stay.
  'service_order_car_arrived',
  'service_order_joined_stay',
  'service_order_position_added',
  'service_order_position_changed',
  'service_order_position_deleted',
  // KAN-812 (appointment.py, order_work.py, planner_follow.py): the order in the planner.
  'service_order_appointment_set',
  'service_order_slot_followed',
  'service_order_work_booked',
  'service_order_no_show_marked',
  'service_order_no_show_ended',
  // KAN-814 (clocks.py, clock_corrections.py): «done» and «open again» on a position; a clock corrected.
  'service_order_position_done',
  'service_order_position_reopened',
  'service_order_clock_corrected',
  // KAN-1005 (clock_corrections.py): worked time the desk added for a technician (ruling 211).
  'service_order_clock_added',
  // KAN-815 (quality_checks.py): a quality check, passed or not.
  'service_order_quality_checked',
  // KAN-816 (billing.py): the time to bill chosen and reopened, the cost ceiling and terms, «Rechnungsbereit».
  'service_order_bill_time_chosen',
  'service_order_bill_time_reopened',
  // KAN-895 (bill_time_reopen.py): more time clocked set a chosen time to bill aside (ruling 233).
  'service_order_bill_time_clocked',
  'service_order_billing_terms_set',
  'service_order_ready_for_billing',
  // KAN-964 (billing.py): «Rechnungsbereit» taken back (ruling 207).
  'service_order_billing_taken_back',
  // KAN-817 (departure.py): the car left — handed over, or «Fahrzeug geht: festhalten» on a cancelled order.
  'service_order_handed_over',
  'service_stay_payment_corrected',
  'service_order_car_left',
  // KAN-862 (vin_arrival.py): the VIN entered; an order joined or left a stay when it was entered on another.
  'service_order_vin_entered',
  'service_order_left_stay',
  // KAN-935 (vin_correction.py): the VIN corrected.
  'service_order_vin_corrected',
])

/** KAN-816: the time to bill chosen or reopened (its choice and minutes), the cost ceiling and the
 * payment terms before → after, the package's total, and a correction that reopened a choice. */
function billingLines(t: Translate, entry: ServiceOrderHistoryEntryRead): string[] {
  const after = entry.after ?? {}
  const before = entry.before ?? {}
  const lines: string[] = []
  const time = (side: Record<string, unknown>) =>
    t('serviceOrderBilling.history.time', {
      choice: t(`serviceOrderBilling.time.chosen.${String(side.choice)}`),
      time: formatBillMinutes(t, String(side.minutes ?? '0')),
    })
  if (entry.action === 'service_order_bill_time_chosen') lines.push(time(after))
  if (entry.action === 'service_order_bill_time_reopened' || entry.action === 'service_order_bill_time_clocked') {
    lines.push(time(before))
  }
  if (entry.action === 'service_order_billing_terms_set') {
    const money = (raw: unknown) => (typeof raw === 'string' ? formatCurrencyChf(Number(raw)) : '—')
    const terms = (raw: unknown) =>
      typeof raw === 'string' ? t(`serviceOrderBilling.terms.codes.${raw}`) : t('serviceOrderBilling.terms.fromRecipientOption')
    if ('costCeiling' in after) {
      lines.push(t('serviceOrderBilling.history.costCeiling', { from: money(before.costCeiling), to: money(after.costCeiling) }))
    }
    if ('paymentTerms' in after) {
      lines.push(t('serviceOrderBilling.history.paymentTerms', { from: terms(before.paymentTerms), to: terms(after.paymentTerms) }))
    }
  }
  if (entry.action === 'service_order_ready_for_billing' && typeof after.roundedTotal === 'string') {
    lines.push(t('serviceOrderBilling.history.total', { total: formatCurrencyChf(Number(after.roundedTotal)) }))
  }
  if (entry.action === 'service_order_clock_corrected' && after.timeToBillReopened) {
    lines.push(t('serviceOrderBilling.history.reopenedByCorrection'))
  }
  return lines
}

/** A position's own state is said by the action («Position erledigt»), never as an order state; and
 * nothing else of the position changes with it (KAN-1252): its text names it in the headline only,
 * even on an entry written before the text stood on both sides. */
const POSITION_STATE_ACTIONS = new Set(['service_order_position_done', 'service_order_position_reopened'])

/** KAN-814: a clock's correction — the person, the old and the new times, and its reason (kept in
 * the audit's `after`, not its `reason` column) — and the clocks a «done» ended. */
function clockLines(t: Translate, entry: ServiceOrderHistoryEntryRead): string[] {
  const after = entry.after ?? {}
  const before = entry.before ?? {}
  const lines: string[] = []
  const span = (from: unknown, to: unknown) =>
    typeof from === 'string' && typeof to === 'string' ? `${zurichDateTime(from)}–${wallClock(to).time}` : '—'
  if (entry.action === 'service_order_clock_corrected') {
    lines.push(t('serviceOrder.history.clock.times', {
      person: typeof after.person === 'string' ? after.person : '—',
      from: span(before.startedAt, before.stoppedAt),
      to: span(after.startedAt, after.stoppedAt),
    }))
    if (typeof after.reason === 'string' && after.reason !== '') lines.push(t('serviceOrder.history.reason', { reason: after.reason }))
  }
  // KAN-1333: worked time the desk added (ruling 211) — for whom, from when to when, and why.
  if (entry.action === 'service_order_clock_added' && typeof after.person === 'string') {
    lines.push(t('serviceOrder.history.fact', { label: after.person, value: span(after.startedAt, after.stoppedAt) }))
    if (typeof after.reason === 'string' && after.reason !== '') lines.push(t('serviceOrder.history.reason', { reason: after.reason }))
  }
  if (entry.action === 'service_order_position_done' && Array.isArray(after.clocksEnded) && after.clocksEnded.length > 0) {
    lines.push(t('serviceOrder.history.clock.ended', { people: after.clocksEnded.join(', ') }))
  }
  return lines
}

const record = (raw: unknown): Record<string, unknown> =>
  typeof raw === 'object' && raw !== null && !Array.isArray(raw) ? (raw as Record<string, unknown>) : {}
const words = (raw: unknown): string | null => (typeof raw === 'string' && raw !== '' ? raw : null)

/** KAN-1333: the facts of the car's arrival and departure, from the entry's own audit row
 * (`stays.py`, `departure.py`) in the words «Annahme» uses: the mileage (flagged when lower than the
 * last reading), the key, the place and the remark; who collected the car, the payment, and a
 * payment's correction before → after. A fact the row does not carry has no line. */
function stayLines(t: Translate, entry: ServiceOrderHistoryEntryRead): string[] {
  const after = entry.after ?? {}
  const lines: string[] = []
  const fact = (labelKey: string, value: string | null) => {
    if (value !== null) lines.push(t('serviceOrder.history.fact', { label: t(labelKey), value }))
  }
  const mileage = () => {
    if (typeof after.mileage !== 'number') return null
    const reading = formatKilometres(after.mileage)
    return typeof after.previousMileage === 'number' && after.mileage < after.previousMileage
      ? `${reading}, ${t('serviceOrder.reception.belowPrevious', { km: formatNumber(after.previousMileage) })}`
      : reading
  }
  const paid = (raw: unknown) => {
    const { amount, method } = record(raw)
    return words(amount) && words(method)
      ? `${formatCurrencyChf(String(amount))} · ${t(`serviceOrder.payment.methods.${String(method)}`)}`
      : null
  }
  const taker = record(after.takenBy)
  if (entry.action === 'service_order_car_arrived') {
    fact('serviceOrder.arrival.mileage', mileage())
    fact('serviceOrder.arrival.keyTag', words(after.keyTag))
    fact('serviceOrder.arrival.parkingPlace', words(after.parkingPlace))
    fact('serviceOrder.history.arrivalRemark', words(after.remark))
  }
  if (entry.action === 'service_order_handed_over') {
    const kind = words(taker.kind)
    fact('serviceOrder.departure.takenBy', words(taker.name) && [taker.name, kind && t(`serviceOrder.departure.takerKind.${kind}`)].filter(Boolean).join(' · '))
    fact('serviceOrder.arrival.mileage', mileage())
    if (after.keyHandedOver === true) {
      lines.push(words(after.keyTag) ? t('serviceOrder.handover.keyWithTag', { tag: after.keyTag }) : t('serviceOrder.handover.key'))
    }
    // A handover from before KAN-1005 kept a tick only: its amount is not known.
    if (after.paymentReceived === true) fact('serviceOrder.departure.paymentReceived', paid(after.payment) ?? t('serviceOrder.payment.amountUnknown'))
  }
  if (entry.action === 'service_order_car_left') {
    // The desk types when a cancelled order's car left (check 41), so it differs from the entry's own time.
    fact('serviceOrder.departure.left', words(after.departedAt) && when(after.departedAt))
    fact('serviceOrder.departure.takenBy', words(taker.name))
  }
  if (entry.action === 'service_stay_payment_corrected') {
    const [from, to] = [paid(entry.before), paid(after)]
    fact('serviceOrder.payment.amount', from && to && `${from} → ${to}`)
  }
  return lines
}

const when = (raw: unknown) => (typeof raw === 'string' && raw !== '' ? zurichDateTime(raw) : '—')
const count = (raw: unknown) => (Array.isArray(raw) ? raw.length : 0)

/** KAN-812: what an entry did in the planner — a time and its slot, work booked, a missed
 * appointment, and the bookings a change released or kept (check 20) — in the user's language. */
function planningLines(t: Translate, entry: ServiceOrderHistoryEntryRead): string[] {
  const after = entry.after ?? {}
  const before = entry.before ?? {}
  const lines: string[] = []
  if (entry.action === 'service_order_appointment_set' || entry.action === 'service_order_slot_followed') {
    const kind = after.kind === 'pick_up' ? 'pickUp' : 'dropOff'
    lines.push(t('serviceOrder.history.planning.time', { kind: t(`serviceOrder.planning.${kind}`), from: when(before.at), to: when(after.at) }))
  }
  if (entry.action === 'service_order_work_booked') {
    const resources = Array.isArray(after.resources) ? after.resources.join(', ') : ''
    lines.push(t('serviceOrder.history.planning.work', { from: when(after.startsAt), to: when(after.endsAt), resources }))
  }
  if (entry.action === 'service_order_no_show_marked') {
    lines.push(t('serviceOrder.history.planning.missed', { at: when(after.missedDropOffAt) }))
  }
  if (entry.action === 'service_order_no_show_ended' && typeof after.endedReason === 'string') {
    lines.push(t('serviceOrder.history.planning.ended', { reason: t(`serviceOrder.noShow.endedReason.${after.endedReason}`) }))
  }
  // KAN-862: the other order the VIN was entered on, as data (`vinEnteredOn`, `toldApartFrom`).
  if (typeof after.vinEnteredOn === 'string') lines.push(t('serviceOrder.history.vin.enteredOn', { order: after.vinEnteredOn }))
  // KAN-935: the one its VIN was corrected on (`vinCorrectedOn`, beside `toldApartFrom` too).
  const corrected = typeof after.vinCorrectedOn === 'string'
  if (typeof after.toldApartFrom === 'string') {
    lines.push(t(`serviceOrder.history.vin.${corrected ? 'toldApartOnCorrection' : 'toldApart'}`, { order: after.toldApartFrom }))
  } else if (corrected) lines.push(t('serviceOrder.history.vin.correctedOn', { order: after.vinCorrectedOn }))
  if (entry.action === 'service_order_quality_checked') {
    const result = t(after.passed === true ? 'serviceOrder.qualityCheck.passed' : 'serviceOrder.qualityCheck.failed')
    lines.push(typeof after.note === 'string' && after.note !== '' ? `${result}: ${after.note}` : result)
    // KAN-1103 (ruling 227): a self-check says so, with its reason.
    if (after.selfCheck === true && typeof after.selfCheckReason === 'string') {
      lines.push(t('serviceOrder.qualityCheck.selfCheckLine', { reason: after.selfCheckReason }))
    }
  }
  const released = count(after.bookingsReleased)
  const kept = count(after.bookingsKept)
  if (released > 0) lines.push(t('serviceOrder.planning.releasedCount', { count: released }))
  if (kept > 0) lines.push(t('serviceOrder.planning.keptCount', { count: kept }))
  return lines
}

// The fields a change shows as before → after, in this order; ids and copies of them stay out. The VIN
// beside the car: it is named by its plate (KAN-942), so a corrected VIN need not change the name.
const SHOWN_FIELDS = ['contactLabel', 'invoiceRecipientLabel', 'driverLabel', 'vehicleLabel', 'vehicleVin', 'advisorLabel', 'state', 'name', 'answerState', 'text', 'time', 'unitPrice', 'rateSource'] as const

function value(t: Translate, field: (typeof SHOWN_FIELDS)[number], snapshot: Snapshot): string {
  const raw = snapshot?.[field]
  if (raw === null || raw === undefined || raw === '') return '—'
  const text = String(raw)
  switch (field) {
    case 'state':
      return t(`serviceOrder.state.${text}`)
    case 'answerState':
      return t(`serviceOrder.answerState.${text}`)
    case 'rateSource':
      return t(`serviceOrder.rateSource.${text}`)
    case 'time': {
      const unit = snapshot?.timeUnit as LabourTimeUnit | undefined
      return unit ? formatLabourTime(t, text, unit) : text
    }
    case 'unitPrice': {
      const entered = snapshot?.priceEntered as string | undefined
      const amount = Number.isFinite(Number(text)) ? formatCurrencyChf(Number(text)) : text
      return entered ? `${amount} ${t(`serviceOrder.history.priceEntered.${entered}`)}` : amount
    }
    default:
      return text
  }
}

function subject(entry: ServiceOrderHistoryEntryRead): string | null {
  const side = entry.after ?? entry.before
  const named = side?.name ?? side?.text ?? side?.job
  return typeof named === 'string' && named !== '' ? named : null
}

function Entry({ entry, locale }: { entry: ServiceOrderHistoryEntryRead; locale: string }) {
  const { t } = useTranslation()
  const action = KNOWN_ACTIONS.has(entry.action) ? t(`serviceOrder.history.actions.${entry.action}`) : t('serviceOrder.history.otherAction')
  const named = subject(entry)
  const headline = named ? t('serviceOrder.history.withSubject', { action, subject: named }) : action
  const actor = entry.actorId ? (entry.actorLabel ?? t('serviceOrder.history.unknownUser')) : t('serviceOrder.history.system')
  const changes =
    entry.before && entry.after && !POSITION_STATE_ACTIONS.has(entry.action)
      ? SHOWN_FIELDS.filter((field) => JSON.stringify(entry.before?.[field] ?? null) !== JSON.stringify(entry.after?.[field] ?? null) ||
          (field === 'time' && entry.before?.timeUnit !== entry.after?.timeUnit) ||
          (field === 'unitPrice' && entry.before?.priceEntered !== entry.after?.priceEntered))
      : []
  return (
    <div
      data-testid="history-entry"
      style={{ display: 'grid', gridTemplateColumns: '150px 1fr auto', gap: 16, padding: '8px 0', borderBottom: `1px solid ${slate[1]}` }}
    >
      <Text size="sm" ff="monospace" c="dimmed">
        {clockDateTime(entry.createdAt, locale)}
      </Text>
      <Stack gap={2}>
        <Text size="sm">{headline}</Text>
        {entry.reason && (
          <Text size="xs" c="dimmed">
            {t('serviceOrder.history.reason', { reason: entry.reason })}
          </Text>
        )}
        {[...planningLines(t, entry), ...stayLines(t, entry), ...clockLines(t, entry), ...billingLines(t, entry)].map((line) => (
          <Text key={line} size="xs" c="dimmed">
            {line}
          </Text>
        ))}
        {changes.map((field) => (
          <Text key={field} size="xs" c="dimmed">
            <Text component="span" fw={500} c={slate[7]}>
              {t(`serviceOrder.history.fields.${field}`)}
            </Text>
            : {value(t, field, entry.before)} → {value(t, field, entry.after)}
          </Text>
        ))}
      </Stack>
      <Text size="sm" c="dimmed">
        {actor}
      </Text>
    </div>
  )
}

/**
 * D3 «Verlauf» (KAN-810 criterion 6), shown over the order page (KAN-1266): the order's history is the platform's
 * audit trail (`GET …/history`), newest first — what happened, to which job
 * or position, who and when, and what changed (before → after) in the user's
 * language, as the contact's history tab renders its audit events.
 */
export function HistoryTab({ orderId, version }: { orderId: string; version: number }) {
  const { t, i18n } = useTranslation()
  const locale = toSwissLocale(i18n.language as SupportedLanguage)
  const history = useQuery({
    // The version is in the key: every change of the order writes an entry.
    queryKey: ['service-order', orderId, 'history', version],
    queryFn: () => api.get<ServiceOrderHistoryRead>(`/service-orders/${orderId}/history`),
  })
  const entries = useMemo(
    () => [...(history.data?.items ?? [])].sort((a, b) => b.createdAt.localeCompare(a.createdAt)),
    [history.data],
  )

  return (
    <Stack gap="xs">
      {history.isLoading && <Loader size="sm" />}
      {history.isError && (
        <Text size="sm" c="red">
          {apiRefusalText(t, history.error, 'serviceOrder.history.loadError')}
        </Text>
      )}
      {history.isSuccess && entries.length === 0 && (
        <Text size="sm" c="dimmed">
          {t('serviceOrder.history.empty')}
        </Text>
      )}
      {entries.map((entry) => (
        <Entry key={entry.id} entry={entry} locale={locale} />
      ))}
    </Stack>
  )
}
