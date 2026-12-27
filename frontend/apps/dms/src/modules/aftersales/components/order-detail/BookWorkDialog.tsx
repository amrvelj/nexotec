import { useEffect, useState } from 'react'
import { MultiSelect, Select, SimpleGrid, Text } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { FormDialog } from '@nexotec/ui-kit'
import { api, ApiError } from '../../../../api/client'
import type { PlannerWarningConfirmation, ServiceOrderJobRead, ServiceOrderRead, WorkBookingCreate } from '../../../../api/types'
import { useIdempotencyKey } from '../../../../shared/useIdempotencyKey'
import { unconfirmedWarnings, wallClock, zurichInstant, zurichToday } from '../../../planning'
import { useOrderTurns } from '../../orderTurns'
import { PlannerWarnings } from './PlannerWarnings'
import { jobTitle } from '../../jobTitle'
import { RefusalAlert } from './RefusalAlert'
import { usePlannerResources } from './usePlannerResources'
import { DateField, TimeField } from '../../../../shared/DateField'

/**
 * KAN-812, criterion 1 — PL3 «Einplanen»: work on one job of the order, on one
 * workplace with the people picked, from, to. The order's car is part of the
 * booking (decision 17) — it is not asked here. The planner's rules are the
 * server's: the car at another workplace, a workplace taken, a person twice on
 * the job are refused in one sentence; outside working hours, before the
 * drop-off, after the pick-up and a blocked resource warn and can be overruled.
 */
export function BookWorkDialog({
  job,
  order,
  onClose,
  onSaved,
  onReload,
}: {
  job: ServiceOrderJobRead | null
  order: ServiceOrderRead
  onClose: () => void
  onSaved: (order: ServiceOrderRead) => void
  onReload: () => void
}) {
  const { t } = useTranslation()
  const turns = useOrderTurns()
  const opened = job !== null
  const resources = usePlannerResources(order.locationId, opened)
  const idempotency = useIdempotencyKey()
  const [workplaceId, setWorkplaceId] = useState<string | null>(null)
  const [personIds, setPersonIds] = useState<string[]>([])
  const [fromDate, setFromDate] = useState('')
  const [fromTime, setFromTime] = useState('')
  const [toDate, setToDate] = useState('')
  const [toTime, setToTime] = useState('')
  const [warnings, setWarnings] = useState<PlannerWarningConfirmation[] | null>(null)
  const [error, setError] = useState<unknown>(null)
  const [formError, setFormError] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)

  useEffect(() => {
    if (!opened) return
    // The day of the drop-off, else today: where the work of the order most often lands.
    const day = order.dropOffAt ? wallClock(order.dropOffAt).date : zurichToday()
    setWorkplaceId(null)
    setPersonIds([])
    setFromDate(day)
    setToDate(day)
    setFromTime('')
    setToTime('')
    setWarnings(null)
    setError(null)
    setFormError(null)
  }, [opened, order.dropOffAt])

  if (!job) return null

  const changed = <T,>(set: (value: T) => void) => (value: T) => {
    set(value)
    setWarnings(null)
    setError(null)
    setFormError(null)
  }

  const submit = async () => {
    if (!workplaceId) return setFormError(t('planner.booking.workNeedsWorkplace'))
    if (!fromDate || !fromTime || !toDate || !toTime) return setFormError(t('planner.booking.timeRequired'))
    const startsAt = zurichInstant(fromDate, fromTime)
    const endsAt = zurichInstant(toDate, toTime)
    if (new Date(endsAt) <= new Date(startsAt)) return setFormError(t('planner.booking.endAfterStart'))
    setSubmitting(true)
    setError(null)
    try {
      const path = `/service-orders/${order.id}/jobs/${job.id}/bookings`
      const body: WorkBookingCreate = { workplaceId, personIds, startsAt, endsAt, confirmedWarnings: warnings ?? [] }
      await turns.takeTurn('bookWork', async () => {
        const updated = await api.post<ServiceOrderRead>(path, body, {
          'If-Match': String(order.version),
          ...idempotency.headers([path, body]),
        })
        idempotency.renew()
        onSaved(updated)
      })
    } catch (err) {
      const shown = err instanceof ApiError ? unconfirmedWarnings(err.details) : null
      if (shown) setWarnings(shown)
      else setError(err)
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <FormDialog
      opened={opened}
      onClose={onClose}
      title={t('serviceOrder.planning.bookTitle', { job: jobTitle(t, job) })}
      onSubmit={submit}
      submitLabel={warnings ? t('planner.booking.saveAnyway') : t('serviceOrder.planning.book')}
      cancelLabel={t('common.cancel')}
      submitting={submitting}
      submitDisabled={turns.pending}
      size="lg"
    >
      <Text size="sm" fw={600} mb="sm">
        {`${t('planner.booking.vehicle')}: ${order.vehicleLabel}`}
      </Text>
      <SimpleGrid cols={{ base: 1, sm: 2 }}>
        <DateField label={`${t('planner.fields.from')} – ${t('planner.fields.date')}`} value={fromDate} onChange={changed(setFromDate)} required />
        <TimeField label={`${t('planner.fields.from')} – ${t('planner.fields.time')}`} value={fromTime} onChange={changed(setFromTime)} required data-autofocus />
        <DateField label={`${t('planner.fields.to')} – ${t('planner.fields.date')}`} value={toDate} onChange={changed(setToDate)} required />
        <TimeField label={`${t('planner.fields.to')} – ${t('planner.fields.time')}`} value={toTime} onChange={changed(setToTime)} required />
      </SimpleGrid>
      <Select
        mt="sm"
        label={t('planner.fields.workplace')}
        data={resources.workplaces}
        value={workplaceId}
        onChange={changed(setWorkplaceId)}
        required
        searchable
      />
      <MultiSelect
        mt="sm"
        label={t('planner.fields.people')}
        data={resources.people}
        value={personIds}
        onChange={changed(setPersonIds)}
        placeholder={personIds.length === 0 ? t('planner.fields.none') : undefined}
        searchable
      />
      {formError && (
        <Text size="sm" c="red" role="alert" mt="sm">
          {formError}
        </Text>
      )}
      {warnings && (
        <div style={{ marginTop: 12 }}>
          <PlannerWarnings warnings={warnings} labels={resources.labels} />
        </div>
      )}
      {error !== null && (
        <div style={{ marginTop: 12 }}>
          <RefusalAlert
            error={error}
            fallbackKey="serviceOrder.saveError"
            onReload={() => {
              onReload()
              onClose()
            }}
          />
        </div>
      )}
    </FormDialog>
  )
}
