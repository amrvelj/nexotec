import { useEffect, useState } from 'react'
import { MultiSelect, SimpleGrid, Text } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { FormDialog } from '@nexotec/ui-kit'
import { api, ApiError } from '../../../../api/client'
import type { AppointmentSet, PlannerWarningConfirmation, ServiceOrderRead } from '../../../../api/types'
import { unconfirmedWarnings, wallClock, zurichInstant } from '../../../planning'
import { useOrderTurns } from '../../orderTurns'
import { PlannerWarnings } from './PlannerWarnings'
import { RefusalAlert } from './RefusalAlert'
import { usePlannerResources } from './usePlannerResources'
import { DateField, TimeField } from '../../../../shared/DateField'

export type AppointmentKind = 'drop_off' | 'pick_up'

/**
 * KAN-812, criterion 2 (decision 12) — «Annahme» or «Abholung»: the time is
 * the order's, and the slot reserved in the planner carries the same time;
 * saving sets or moves both in one step. The slot holds the resources picked
 * here (the signed-in user's own by default) and is as long as the Betrieb's
 * slot length. Work the new time leaves outside is marked «neu einplanen» by
 * the planner. Every rule is the server's: a refusal is said in one sentence,
 * a warning is listed and can be overruled.
 */
export function AppointmentDialog({
  opened,
  kind,
  order,
  onClose,
  onSaved,
  onReload,
}: {
  opened: boolean
  kind: AppointmentKind
  order: ServiceOrderRead
  onClose: () => void
  onSaved: (order: ServiceOrderRead) => void
  onReload: () => void
}) {
  const { t } = useTranslation()
  const turns = useOrderTurns()
  const resources = usePlannerResources(order.locationId, opened)
  const slot = kind === 'drop_off' ? order.planning.dropOff : order.planning.pickUp
  const [date, setDate] = useState('')
  const [time, setTime] = useState('')
  const [resourceIds, setResourceIds] = useState<string[]>([])
  const [warnings, setWarnings] = useState<PlannerWarningConfirmation[] | null>(null)
  const [error, setError] = useState<unknown>(null)
  const [formError, setFormError] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)

  useEffect(() => {
    if (!opened) return
    const shown = slot.at ? wallClock(slot.at) : null
    setDate(shown?.date ?? '')
    setTime(shown?.time ?? '')
    setResourceIds(slot.reserved ? slot.resources.map((r) => r.resourceId) : [])
    setWarnings(null)
    setError(null)
    setFormError(null)
  }, [opened, slot])

  // The signed-in user's own person resource is the slot's default, once the list has come.
  useEffect(() => {
    if (opened && resourceIds.length === 0 && !slot.reserved && resources.mine) setResourceIds([resources.mine])
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [opened, resources.mine])

  const changed = <T,>(set: (value: T) => void) => (value: T) => {
    set(value)
    setWarnings(null)
    setError(null)
    setFormError(null)
  }

  const submit = async () => {
    if (!date || !time) return setFormError(t('serviceOrder.planning.timeRequired'))
    if (resourceIds.length === 0) return setFormError(t('serviceOrder.planning.slotNeedsResource'))
    setSubmitting(true)
    setError(null)
    try {
      const body: AppointmentSet = { at: zurichInstant(date, time), resourceIds, confirmedWarnings: warnings ?? [] }
      await turns.takeTurn('appointment', async () => {
        const updated = await api.put<ServiceOrderRead>(`/service-orders/${order.id}/appointment/${kind}`, body, {
          'If-Match': String(order.version),
        })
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

  const options = [
    { group: t('planner.fields.people'), items: resources.people },
    { group: t('planner.fields.workplaces'), items: resources.workplaces },
  ]

  return (
    <FormDialog
      opened={opened}
      onClose={onClose}
      title={t(`serviceOrder.planning.${kind === 'drop_off' ? 'dropOffTitle' : 'pickUpTitle'}`)}
      onSubmit={submit}
      submitLabel={warnings ? t('planner.booking.saveAnyway') : t('serviceOrder.planning.save')}
      cancelLabel={t('common.cancel')}
      submitting={submitting}
      submitDisabled={turns.pending}
      size="lg"
    >
      <SimpleGrid cols={{ base: 1, sm: 2 }}>
        <DateField label={t('planner.fields.date')} value={date} onChange={changed(setDate)} required data-autofocus />
        <TimeField label={t('planner.fields.time')} value={time} onChange={changed(setTime)} required />
      </SimpleGrid>
      <MultiSelect
        mt="sm"
        label={t('serviceOrder.planning.slotResources')}
        data={options}
        value={resourceIds}
        onChange={changed(setResourceIds)}
        searchable
        required
      />
      <Text size="xs" c="dimmed" mt="xs">
        {t('serviceOrder.planning.slotNote')}
      </Text>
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
