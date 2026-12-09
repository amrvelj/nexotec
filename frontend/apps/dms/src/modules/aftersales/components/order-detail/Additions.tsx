import { useEffect, useState } from 'react'
import { Group, Radio, Select, Stack, Text, TextInput } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { FormDialog } from '@nexotec/ui-kit'
import { api } from '../../../../api/client'
import type {
  AnswerChannel,
  AnswerResult,
  ServiceOrderPositionRead,
  ServiceOrderRead,
} from '../../../../api/types'
import { useIdempotencyKey } from '../../../../hooks/useIdempotencyKey'
import { formatCurrencyChf } from '../../../../utils/format'
import { decimal } from '../../serviceOrderOptions'
import { RefusalAlert } from './RefusalAlert'

type Translate = (key: string, options?: Record<string, unknown>) => string

export type PriceChangeRead = NonNullable<ServiceOrderPositionRead['priceChanges']>[number]

const CHANNELS: AnswerChannel[] = ['desk', 'phone', 'message']


/**
 * KAN-1005 PR-6 (D3 = A, check 136): a job opened by an asked addition reads «Ergänzung n: <name>»
 * in the user's language; every other job reads its name. The server keeps n and the name.
 */
export function jobTitle(t: Translate, job: { name: string; additionNumber?: number | null }): string {
  return job.additionNumber != null
    ? t('serviceOrder.addition.title', { number: job.additionNumber, name: job.name })
    : job.name
}

export const chf = (value: string) => formatCurrencyChf(decimal(value))

/**
 * The answer to a «Preisänderung» (check 143), with the job answer's fields: the answer, how it
 * came, and the note — required on a decline (the server's rule, said at the field).
 */
export function PriceChangeAnswerDialog({
  order,
  change,
  onClose,
  onSaved,
  onReload,
}: {
  order: ServiceOrderRead
  change: PriceChangeRead | null
  onClose: () => void
  onSaved: (order: ServiceOrderRead) => void
  onReload: () => void
}) {
  const { t } = useTranslation()
  const idempotency = useIdempotencyKey()
  const [result, setResult] = useState<AnswerResult | null>(null)
  const [channel, setChannel] = useState<AnswerChannel>('desk')
  const [note, setNote] = useState('')
  const [showMissing, setShowMissing] = useState(false)
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<unknown>(null)

  useEffect(() => {
    if (change) {
      setResult(null)
      setChannel('desk')
      setNote('')
      setShowMissing(false)
      setError(null)
    }
  }, [change])

  const noteMissing = result === 'declined' && note.trim() === ''

  const submit = async () => {
    if (!change) return
    if (result === null || noteMissing) {
      setShowMissing(true)
      return
    }
    setSubmitting(true)
    setError(null)
    try {
      const body: { result: AnswerResult; channel: AnswerChannel; note?: string } = { result, channel }
      if (note.trim() !== '') body.note = note.trim()
      const path = `/service-orders/${order.id}/price-changes/${change.id}/answer`
      const updated = await api.post<ServiceOrderRead>(path, body, {
        'If-Match': String(order.version),
        ...idempotency.headers([path, body]),
      })
      idempotency.renew()
      onSaved(updated)
    } catch (err) {
      setError(err)
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <FormDialog
      opened={change !== null}
      onClose={onClose}
      title={change ? t('serviceOrder.priceChange.title', { text: change.text }) : ''}
      onSubmit={submit}
      submitLabel={t('serviceOrder.answer.save')}
      cancelLabel={t('common.cancel')}
      submitting={submitting}
    >
      {change && (
        <Stack gap="md">
          <Text size="sm">
            {t('serviceOrder.priceChange.summary', {
              old: chf(change.oldGross),
              new: chf(change.newGross),
              difference: chf(change.diffGross),
            })}
          </Text>
          <Select
            label={t('serviceOrder.answer.channelLabel')}
            data={CHANNELS.map((value) => ({ value, label: t(`serviceOrder.answer.channel.${value}`) }))}
            value={channel}
            onChange={(value) => value && setChannel(value as AnswerChannel)}
            allowDeselect={false}
          />
          <Radio.Group
            label={t('serviceOrder.priceChange.resultLabel')}
            value={result ?? ''}
            onChange={(value) => setResult(value as AnswerResult)}
            error={showMissing && result === null ? t('serviceOrder.priceChange.resultRequired') : undefined}
          >
            <Group gap="md" mt={4}>
              <Radio value="accepted" label={t('serviceOrder.answer.result.accepted')} />
              <Radio value="declined" label={t('serviceOrder.answer.result.declined')} />
            </Group>
          </Radio.Group>
          <TextInput
            label={t('serviceOrder.priceChange.note')}
            value={note}
            onChange={(event) => setNote(event.currentTarget.value)}
            maxLength={1000}
            error={showMissing && noteMissing ? t('serviceOrder.priceChange.noteRequired') : undefined}
          />
          {error !== null && <RefusalAlert error={error} fallbackKey="serviceOrder.saveError" onReload={onReload} />}
        </Stack>
      )}
    </FormDialog>
  )
}
