import { useEffect, useState } from 'react'
import { Alert, Select, SimpleGrid, Stack, Text, Textarea } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { FormDialog } from '@nexotec/ui-kit'
import { ApiError, api } from '../../../../api/client'
import type { ClockAdded, OrderClockRead, PositionDoneFor, ServiceOrderPositionRead, ServiceOrderRead } from '../../../../api/types'
import { useAdvisorOptions } from '../../../../hooks/useAdvisorOptions'
import { useIdempotencyKey } from '../../../../hooks/useIdempotencyKey'
import { useMissingFields } from '../../../../shared/useMissingFields'
import { wallClock, zurichInstant } from '../../../planning'
import type { ChangeTurns } from '../order-closing/useOrderBilling'
import { RefusalAlert } from './RefusalAlert'
import { DateField, TimeField } from '../../../../shared/DateField'

/** The people a position can be finished for: the Betrieb's active users — the rule the server
 * checks (`get_active_user_acting_in`), the same list as the advisor's. */
function useTechnicianOptions() {
  return useAdvisorOptions()
}

/**
 * «Erledigt für …» (KAN-1005; ruling 211, slice 1 table 3.3, check 50): the desk marks a labour
 * position done for a named technician who went home without tapping «Fertig», always with a
 * reason. The position then shows his name, who recorded it, when and why; he is told. While
 * somebody else is still clocked on it the server names them (`…_colleague_clocked`) and the
 * dialog asks once more, as the phone does (check 28). If-Match: the order's version.
 */
export function DoneForDialog({
  order,
  position,
  turns,
  onClose,
  onOrder,
  onReload,
}: {
  order: ServiceOrderRead
  position: ServiceOrderPositionRead | null
  /** On «Abschluss» the page's changes take turns (KAN-1686); the order page has none. */
  turns?: ChangeTurns
  onClose: () => void
  onOrder: (order: ServiceOrderRead) => void
  onReload: () => void
}) {
  const { t } = useTranslation()
  const idempotency = useIdempotencyKey()
  const technicians = useTechnicianOptions()
  const [userId, setUserId] = useState<string | null>(null)
  const [reason, setReason] = useState('')
  const [confirmNames, setConfirmNames] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<unknown>(null)
  const missing = useMissingFields({
    userId: userId ? undefined : t('serviceOrder.workTime.doneForDialog.technicianMissing'),
    reason: reason.trim() ? undefined : t('serviceOrder.workTime.doneForDialog.reasonMissing'),
  })

  useEffect(() => {
    if (position) {
      setUserId(null)
      setReason('')
      setConfirmNames(null)
      setError(null)
      missing.reset()
    }
  }, [position, missing.reset])

  if (!position) return null
  const path = `/service-orders/${order.id}/positions/${position.id}/done-for`
  const pending = turns?.pending ?? false

  const submit = async () => {
    if (!missing.guard() || !userId) return
    setSubmitting(true)
    setError(null)
    const send = async () => {
      const body: PositionDoneFor = { userId, reason: reason.trim(), confirmWhileClocked: confirmNames !== null }
      const updated = await api.post<ServiceOrderRead>(path, body, {
        'If-Match': String(order.version),
        ...idempotency.headers([path, body, order.version]),
      })
      idempotency.renew()
      onOrder(updated)
    }
    try {
      await (turns ? turns.takeTurn('doneFor', send) : send())
    } catch (err) {
      if (err instanceof ApiError && err.details?.reason === 'service_order_position_colleague_clocked' && confirmNames === null) {
        // Check 28: somebody else is clocked on it — asked once more, naming them.
        const people = (err.details.people as Array<{ label: string }> | undefined) ?? []
        setConfirmNames(people.map((person) => person.label).join(', '))
      } else {
        setError(err)
      }
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <FormDialog
      opened
      onClose={onClose}
      title={t('serviceOrder.workTime.doneForDialog.title')}
      onSubmit={submit}
      submitLabel={t('serviceOrder.workTime.doneForDialog.submit')}
      cancelLabel={t('common.cancel')}
      submitting={submitting}
      submitDisabled={pending}
    >
      <Stack gap="sm" data-testid="done-for-dialog">
        <Text size="sm" c="dimmed">
          {t('serviceOrder.workTime.doneForDialog.context', { position: position.text })} · {order.orderNumber}
        </Text>
        <Select
          label={t('serviceOrder.workTime.doneForDialog.technician')}
          data={technicians.options}
          value={userId}
          onChange={setUserId}
          searchable
          required
          error={missing.error('userId')}
        />
        <Textarea
          label={t('serviceOrder.workTime.doneForDialog.reason')}
          required
          error={missing.error('reason')}
          value={reason}
          maxLength={500}
          autosize
          minRows={2}
          onChange={(e) => setReason(e.currentTarget.value)}
        />
        <Text size="xs" c="dimmed">
          {t('serviceOrder.workTime.doneForDialog.clockedNote')}
        </Text>
        {confirmNames !== null && (
          <Alert color="yellow" data-testid="done-for-confirm">
            {t('serviceOrder.workTime.doneForDialog.confirmColleagues', { names: confirmNames })}
          </Alert>
        )}
        {error !== null && <RefusalAlert error={error} fallbackKey="serviceOrder.workTime.doneForDialog.failed" onReload={onReload} />}
      </Stack>
    </FormDialog>
  )
}

/**
 * «Zeit nachtragen» (KAN-1005; ruling 211, slice 1 table 3.5, check 51): the desk adds worked
 * time for a technician who did not clock — a date, from, to and why, read in Europe/Zurich. The
 * server refuses what a correction refuses (an overlap with another clock of his, a time in the
 * future, an end before the start, before the car was received, a frozen order) and tells him.
 */
export function AddTimeDialog({
  order,
  position,
  onClose,
  onSaved,
  onReload,
}: {
  order: ServiceOrderRead
  position: ServiceOrderPositionRead | null
  onClose: () => void
  onSaved: (clock: OrderClockRead) => void
  onReload: () => void
}) {
  const { t } = useTranslation()
  const idempotency = useIdempotencyKey()
  const technicians = useTechnicianOptions()
  const [userId, setUserId] = useState<string | null>(null)
  const [date, setDate] = useState('')
  const [start, setStart] = useState('')
  const [end, setEnd] = useState('')
  const [reason, setReason] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<unknown>(null)
  const missing = useMissingFields({
    userId: userId ? undefined : t('serviceOrder.workTime.addTimeDialog.technicianMissing'),
    date: date ? undefined : t('serviceOrder.workTime.addTimeDialog.dateMissing'),
    start: start ? undefined : t('serviceOrder.workTime.addTimeDialog.startMissing'),
    end: end ? undefined : t('serviceOrder.workTime.addTimeDialog.endMissing'),
    reason: reason.trim() ? undefined : t('serviceOrder.workTime.addTimeDialog.reasonMissing'),
  })

  useEffect(() => {
    if (position) {
      setUserId(null)
      setDate(wallClock(new Date().toISOString()).date)
      setStart('')
      setEnd('')
      setReason('')
      setError(null)
      missing.reset()
    }
  }, [position, missing.reset])

  if (!position) return null
  const path = `/service-orders/${order.id}/clocks`

  const submit = async () => {
    if (!missing.guard() || !userId) return
    setSubmitting(true)
    setError(null)
    try {
      const body: ClockAdded = {
        positionId: position.id,
        userId,
        startedAt: zurichInstant(date, start),
        stoppedAt: zurichInstant(date, end),
        reason: reason.trim(),
      }
      const clock = await api.post<OrderClockRead>(path, body, idempotency.headers([path, body]))
      idempotency.renew()
      onSaved(clock)
    } catch (err) {
      setError(err)
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <FormDialog
      opened
      onClose={onClose}
      title={t('serviceOrder.workTime.addTimeDialog.title')}
      onSubmit={submit}
      submitLabel={t('serviceOrder.workTime.addTimeDialog.submit')}
      cancelLabel={t('common.cancel')}
      submitting={submitting}
    >
      <Stack gap="sm" data-testid="add-time-dialog">
        <Text size="sm" c="dimmed">
          {t('serviceOrder.workTime.addTimeDialog.context', { position: position.text })} · {order.orderNumber}
        </Text>
        <Select
          label={t('serviceOrder.workTime.addTimeDialog.technician')}
          data={technicians.options}
          value={userId}
          onChange={setUserId}
          searchable
          required
          error={missing.error('userId')}
        />
        <SimpleGrid cols={3} spacing="sm">
          <DateField label={t('serviceOrder.workTime.addTimeDialog.date')} value={date} required
            error={missing.error('date')} onChange={setDate} />
          <TimeField label={t('serviceOrder.workTime.addTimeDialog.start')} value={start} required
            error={missing.error('start')} onChange={setStart} />
          <TimeField label={t('serviceOrder.workTime.addTimeDialog.end')} value={end} required
            error={missing.error('end')} onChange={setEnd} />
        </SimpleGrid>
        <Textarea
          label={t('serviceOrder.workTime.addTimeDialog.reason')}
          required
          error={missing.error('reason')}
          value={reason}
          maxLength={500}
          autosize
          minRows={2}
          onChange={(e) => setReason(e.currentTarget.value)}
        />
        <Text size="xs" c="dimmed">
          {t('serviceOrder.workTime.addTimeDialog.note')}
        </Text>
        {error !== null && <RefusalAlert error={error} fallbackKey="serviceOrder.workTime.addTimeDialog.failed" onReload={onReload} />}
      </Stack>
    </FormDialog>
  )
}
