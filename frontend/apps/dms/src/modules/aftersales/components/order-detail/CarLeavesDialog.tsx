import { useEffect, useState } from 'react'
import { SimpleGrid, Stack, Text, TextInput } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { FormDialog } from '@nexotec/ui-kit'
import { api } from '../../../../api/client'
import type { CancelledDepartureCreate, ServiceOrderRead } from '../../../../api/types'
import { useIdempotencyKey } from '../../../../shared/useIdempotencyKey'
import { useMissingFields } from '../../../../shared/useMissingFields'
import { wallClock, zurichInstant } from '../../../planning'
import { useOrderTurns } from '../../orderTurns'
import { RefusalAlert } from './RefusalAlert'
import { DateField, TimeField } from '../../../../shared/DateField'

/**
 * «Fahrzeug geht: festhalten» (KAN-817; the slice page, table 3.4, check 41): the car of a
 * cancelled order leaves the Betrieb — who took it, and when (Europe/Zurich, now by default).
 * No signature. The server refuses while another order holds the car, and a time before its
 * arrival or ahead of now, each in one sentence.
 */
export function CarLeavesDialog({
  opened,
  order,
  onClose,
  onSaved,
  onReload,
}: {
  opened: boolean
  order: ServiceOrderRead
  onClose: () => void
  onSaved: (order: ServiceOrderRead) => void
  onReload: () => void
}) {
  const { t } = useTranslation()
  const turns = useOrderTurns()
  const idempotency = useIdempotencyKey()
  const [who, setWho] = useState('')
  const [date, setDate] = useState('')
  const [time, setTime] = useState('')
  const [shown, setShown] = useState<{ date: string; time: string; at: string } | null>(null)
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<unknown>(null)
  const missing = useMissingFields({
    who: who.trim() ? undefined : t('serviceOrder.carLeaves.whoMissing'),
    when: date && time ? undefined : t('serviceOrder.carLeaves.timeMissing'),
  })

  useEffect(() => {
    if (opened) {
      const now = new Date().toISOString()
      const clock = wallClock(now)
      // The order's contact as a start — never a company's: a company does not take a car.
      setWho(order.stay?.contactIsBusiness ? '' : order.contact.label)
      setDate(clock.date)
      setTime(clock.time)
      setShown({ ...clock, at: now })
      setError(null)
      missing.reset()
    }
  }, [opened, order.contact.label, order.stay?.contactIsBusiness, missing.reset])

  const submit = async () => {
    if (!missing.guard()) return
    setSubmitting(true)
    setError(null)
    try {
      // «Now», left as shown, is the instant the dialog opened — never the start of its minute,
      // which can lie before an arrival in that same minute.
      const departedAt = shown && date === shown.date && time === shown.time ? shown.at : zurichInstant(date, time)
      const body: CancelledDepartureCreate = { takenByName: who.trim(), departedAt }
      const path = `/service-orders/${order.id}/cancelled-departure`
      await turns.takeTurn('carLeaves', async () => {
        const updated = await api.post<ServiceOrderRead>(path, body, {
          'If-Match': String(order.version),
          ...idempotency.headers([path, body]),
        })
        idempotency.renew()
        onSaved(updated)
      })
    } catch (err) {
      setError(err)
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <FormDialog
      opened={opened}
      onClose={onClose}
      title={t('serviceOrder.carLeaves.title')}
      onSubmit={submit}
      submitLabel={t('serviceOrder.carLeaves.submit')}
      cancelLabel={t('common.cancel')}
      submitting={submitting}
      submitDisabled={turns.pending}
    >
      <Stack gap="sm">
        <Text size="sm" c="dimmed">
          {t('serviceOrder.carLeaves.intro')}
        </Text>
        <TextInput
          label={t('serviceOrder.carLeaves.who')}
          value={who}
          onChange={(e) => setWho(e.currentTarget.value)}
          maxLength={200}
          required
          data-autofocus
          error={missing.error('who')}
        />
        <SimpleGrid cols={2} spacing="sm">
          <DateField label={t('serviceOrder.carLeaves.date')} value={date} required
            error={missing.error('when')} onChange={setDate} />
          <TimeField label={t('serviceOrder.carLeaves.time')} value={time} required
            onChange={setTime} />
        </SimpleGrid>
        {error !== null && (
          <RefusalAlert
            error={error}
            fallbackKey="serviceOrder.carLeaves.error"
            onReload={() => {
              onReload()
              onClose()
            }}
          />
        )}
      </Stack>
    </FormDialog>
  )
}
