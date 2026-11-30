import { useEffect, useState } from 'react'
import { Stack, Text, Textarea, TextInput } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { FormDialog } from '@nexotec/ui-kit'
import { api } from '../../../api/client'
import type { ClockCorrection, ClockRead, CorrectedClockRead } from '../../../api/types'
import { useFieldHint } from '../../../hooks/useFieldHint'
import { useIdempotencyKey } from '../../../hooks/useIdempotencyKey'
import { wallClock, zurichInstant } from '../../planning'
import { useMissingFields } from '../../../shared/useMissingFields'
import { RefusalAlert } from './order-detail/RefusalAlert'

/**
 * «Stempelung korrigieren» (KAN-814; decision 81, checks 30 and 31). The technician's own
 * stopped clock of today on his phone (`requireReason` false: the server asks for a reason
 * only when the time gets longer, and says so); the desk's D21 (part 4c) is to reuse it with a
 * reason required. The times are the clock's day in Europe/Zurich; the shown ones go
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
  const missing = useMissingFields({
    start: start ? undefined : t('workshop.correct.missingTime'),
    end: end ? undefined : t('workshop.correct.missingTime'),
    // At the desk always a reason (check 31); on the phone the server asks only when the time gets longer.
    reason: requireReason && !reason.trim() ? t('workshop.correct.missingReason') : undefined,
  })

  useEffect(() => {
    if (opened && clock) {
      setStart(wallClock(clock.startedAt).time)
      setEnd(clock.stoppedAt ? wallClock(clock.stoppedAt).time : '')
      setReason('')
      setError(null)
      missing.reset()
    }
  }, [opened, clock, missing.reset])

  if (!clock || !clock.stoppedAt) return null
  const stoppedAt = clock.stoppedAt
  // A time he did not change goes back as the very instant it was, seconds included: the server
  // compares to the millisecond, and a clock chained to the one before it starts at that one's
  // stop — re-reading «09:30» as 09:30:00 would overlap it, or make an unchanged save a correction.
  // A changed time keeps its own Zurich day: the start the start's, the end the stop's (a clock
  // the desk corrects may run past midnight).
  const instant = (shown: string, original: string) =>
    shown === wallClock(original).time ? original : zurichInstant(wallClock(original).date, shown)

  const submit = async () => {
    if (!missing.guard()) return
    setSubmitting(true)
    setError(null)
    try {
      const body: ClockCorrection = {
        expectedStartedAt: clock.startedAt,
        expectedStoppedAt: stoppedAt,
        startedAt: instant(start, clock.startedAt),
        stoppedAt: instant(end, stoppedAt),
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
        <TextInput type="time" label={t('workshop.correct.start')} value={start} required error={missing.error('start')}
          onChange={(e) => setStart(e.currentTarget.value)} />
        <TextInput type="time" label={t('workshop.correct.end')} value={end} required error={missing.error('end')}
          onChange={(e) => setEnd(e.currentTarget.value)} />
        <Textarea
          {...(requireReason ? { label: t('workshop.correct.reason') } : hint(t('workshop.correct.reason'), t('workshop.correct.reasonHint')))}
          required={requireReason}
          error={missing.error('reason')}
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
