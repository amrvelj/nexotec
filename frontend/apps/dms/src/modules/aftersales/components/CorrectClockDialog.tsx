import { useEffect, useState } from 'react'
import { Stack, Text, Textarea, TextInput } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { FormDialog } from '@nexotec/ui-kit'
import { api } from '../../../api/client'
import type { ClockCorrection, ClockRead, CorrectedClockRead } from '../../../api/types'
import { useFieldHint } from '../../../hooks/useFieldHint'
import { useIdempotencyKey } from '../../../hooks/useIdempotencyKey'
import { wallClock, zurichInstant } from '../../planning'
import { RefusalAlert } from './order-detail/RefusalAlert'

/**
 * «Stempelung korrigieren» (KAN-814; decision 81, checks 30 and 31). The technician's own
 * stopped clock of today on his phone (`requireReason` false: the server asks for a reason
 * only when the time gets longer, and says so); at the desk (D21, part 4c) any stopped clock,
 * always with a reason. The times are the clock's day in Europe/Zurich; the shown ones go
 * back as `expected…`, so a clock corrected meanwhile is refused, never overwritten.
 */
export function CorrectClockDialog({
  opened,
  clock,
  path,
  requireReason,
  onClose,
  onSaved,
  onReload,
}: {
  opened: boolean
  clock: ClockRead | null
  /** The correction route: the phone's `/technician/clocks/{id}/corrections` or the desk's. */
  path: string
  requireReason: boolean
  onClose: () => void
  onSaved: (corrected: CorrectedClockRead) => void
  onReload: () => void
}) {
  const { t } = useTranslation()
  const idempotency = useIdempotencyKey()
  const hint = useFieldHint()
  const [start, setStart] = useState('')
  const [end, setEnd] = useState('')
  const [reason, setReason] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<unknown>(null)

  useEffect(() => {
    if (opened && clock) {
      setStart(wallClock(clock.startedAt).time)
      setEnd(clock.stoppedAt ? wallClock(clock.stoppedAt).time : '')
      setReason('')
      setError(null)
    }
  }, [opened, clock])

  if (!clock || !clock.stoppedAt) return null
  const day = wallClock(clock.startedAt).date

  const submit = async () => {
    setSubmitting(true)
    setError(null)
    try {
      const body: ClockCorrection = {
        expectedStartedAt: clock.startedAt,
        expectedStoppedAt: clock.stoppedAt as string,
        startedAt: zurichInstant(day, start),
        stoppedAt: zurichInstant(day, end),
        reason: reason.trim() || null,
      }
      const corrected = await api.post<CorrectedClockRead>(path, body, idempotency.headers([path, body]))
      idempotency.renew()
      onSaved(corrected)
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
      title={t('workshop.correct.title')}
      onSubmit={submit}
      submitLabel={t('workshop.correct.submit')}
      cancelLabel={t('common.cancel')}
      submitting={submitting}
    >
      <Stack gap="sm">
        <Text size="sm" c="dimmed" data-testid="correct-clock-context">
          {clock.userLabel} · {clock.positionText} · {clock.orderNumber}
        </Text>
        <TextInput type="time" label={t('workshop.correct.start')} value={start} required
          onChange={(e) => setStart(e.currentTarget.value)} />
        <TextInput type="time" label={t('workshop.correct.end')} value={end} required
          onChange={(e) => setEnd(e.currentTarget.value)} />
        <Textarea
          {...(requireReason ? { label: t('workshop.correct.reason') } : hint(t('workshop.correct.reason'), t('workshop.correct.reasonHint')))}
          required={requireReason}
          value={reason}
          maxLength={500}
          autosize
          minRows={2}
          onChange={(e) => setReason(e.currentTarget.value)}
        />
        {error !== null && <RefusalAlert error={error} fallbackKey="workshop.correct.failed" onReload={onReload} />}
      </Stack>
    </FormDialog>
  )
}
