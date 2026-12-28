import { useEffect, useState } from 'react'
import { SimpleGrid, Stack, Text, Textarea } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { FormDialog } from '@nexotec/ui-kit'
import { api } from '../../../api/client'
import type { ClockCorrection, ClockRead, CorrectedClockRead } from '../../../api/types'
import { useFieldHint } from '../../../shared/useFieldHint'
import { useIdempotencyKey } from '../../../shared/useIdempotencyKey'
import { wallClock, zurichInstant } from '../../planning'
import { useMissingFields } from '../../../shared/useMissingFields'
import { RefusalAlert } from './order-detail/RefusalAlert'
import { DateField, TimeField } from '../../../shared/DateField'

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
  withDates = false,
  send = (post) => post(),
  onClose,
  onSaved,
  onReload,
}: {
  opened: boolean
  clock: ClockRead | null
  /** The correction route: the phone's `/technician/clocks/{id}/corrections` or the desk's. */
  path: string
  requireReason: boolean
  /** The desk (D21) corrects a clock of any day, so each time comes with its date; the phone
   * corrects today's only and shows times alone. */
  withDates?: boolean
  /** Sends the correction. The phone keeps what becomes of it, for the screen he is on by then (KAN-1702). */
  send?: (post: () => Promise<void>) => Promise<void>
  onClose: () => void
  onSaved: (corrected: CorrectedClockRead) => void
  onReload: () => void
}) {
  const { t } = useTranslation()
  const idempotency = useIdempotencyKey()
  const hint = useFieldHint()
  const [start, setStart] = useState('')
  const [end, setEnd] = useState('')
  const [startDate, setStartDate] = useState('')
  const [endDate, setEndDate] = useState('')
  const [reason, setReason] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<unknown>(null)
  const missing = useMissingFields({
    start: start && startDate ? undefined : t('workshop.correct.missingTime'),
    end: end && endDate ? undefined : t('workshop.correct.missingTime'),
    // At the desk always a reason (check 31); on the phone the server asks only when the time gets longer.
    reason: requireReason && !reason.trim() ? t('workshop.correct.missingReason') : undefined,
  })

  useEffect(() => {
    if (opened && clock) {
      setStart(wallClock(clock.startedAt).time)
      setStartDate(wallClock(clock.startedAt).date)
      setEnd(clock.stoppedAt ? wallClock(clock.stoppedAt).time : '')
      setEndDate(clock.stoppedAt ? wallClock(clock.stoppedAt).date : '')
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
  // A changed time is read on its date in Zurich — at the desk the date shown beside it, on the
  // phone the original's own day (start the start's, end the stop's: a clock may run past midnight).
  const instant = (date: string, time: string, original: string) => {
    const shown = wallClock(original)
    return date === shown.date && time === shown.time ? original : zurichInstant(date, time)
  }

  const submit = async () => {
    if (!missing.guard()) return
    setSubmitting(true)
    setError(null)
    try {
      const body: ClockCorrection = {
        expectedStartedAt: clock.startedAt,
        expectedStoppedAt: stoppedAt,
        startedAt: instant(startDate, start, clock.startedAt),
        stoppedAt: instant(endDate, end, stoppedAt),
        reason: reason.trim() || null,
      }
      await send(async () => {
        const corrected = await api.post<CorrectedClockRead>(path, body, idempotency.headers([path, body]))
        idempotency.renew()
        onSaved(corrected)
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
        {(['start', 'end'] as const).map((field) => {
          const [date, setDate, time, setTime] =
            field === 'start' ? [startDate, setStartDate, start, setStart] : [endDate, setEndDate, end, setEnd]
          return (
            <SimpleGrid key={field} cols={withDates ? 2 : 1} spacing="sm">
              {withDates && (
                <DateField label={t(`workshop.correct.${field}Date`)} value={date} required
                  error={missing.error(field)} onChange={setDate} />
              )}
              <TimeField label={t(`workshop.correct.${field}`)} value={time} required
                error={withDates ? undefined : missing.error(field)} onChange={setTime} />
            </SimpleGrid>
          )
        })}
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
