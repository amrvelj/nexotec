import { useState, type ComponentType } from 'react'
import { Stack, Text } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { FormDialog } from '@nexotec/ui-kit'
import { api } from '../../../api/client'
import type { WorktimeDayRead, WorktimePresenceWrite } from '../../../api/types'
import { toSwissLocale, type SupportedLanguage } from '../../../i18n'
import { formatDateOnly, isoWeekday, weekdayName } from '../../../shared/format'
import { RefusalAlert } from '../../../shared/RefusalAlert'
import { useFocusRefused } from '../../../shared/useFocusRefused'
import { useIdempotencyKey } from '../../../shared/useIdempotencyKey'
import { useMissingFields } from '../../../shared/useMissingFields'
import { useSave } from '../../../shared/useSave'
import { correctionsPath } from '../dayQueries'
import { stampTime } from '../myStamp'
import { formToTimes, presenceProblems, presenceToForm, reasonProblem } from '../presenceForm'
import { EndFields } from './EndFields'
import type { ReasonFieldProps } from './ReasonField'

export interface MissingEnd {
  id: string
  day: string
  startedAt: string
  version: number
}

/** «Gehen fehlt» (FR-Z-05): the person says when they left. No time is proposed, for nobody knows it (Z-RULE-2). */
export function MissingEndDialog({
  dealershipId,
  missing: presence,
  reasonField: ReasonField,
  onClose,
  onSaved,
  onReload,
}: {
  dealershipId: string
  missing: MissingEnd
  /** Given where the day's `may.completeNeedsReason` asks for one; never for the person's own end. Handed in, because its
   * texts are the module's and this dialog is part of the start-up code. */
  reasonField?: ComponentType<ReasonFieldProps>
  onClose: () => void
  onSaved: () => void
  onReload: () => void
}) {
  const { t, i18n } = useTranslation()
  const locale = toSwissLocale(i18n.language as SupportedLanguage)
  const { startedAt, day } = presence
  const [form, setForm] = useState(() => presenceToForm({ startedAt, endedAt: null }))
  const [reason, setReason] = useState('')
  const { refusal, reloadLabel, submitting, submit } = useSave('shell.stamp.times.failed')
  const { ref, focus } = useFocusRefused()
  const createKey = useIdempotencyKey()
  const missing = useMissingFields({
    end: presenceProblems(t, form, day, { endNeeded: true }).end,
    reason: reasonProblem(t, reason, ReasonField !== undefined),
  })

  const send = async () => {
    const path = correctionsPath(dealershipId, presence.id)
    const body: WorktimePresenceWrite = { ...formToTimes(form, day, { startedAt, endedAt: null }), reason: reason.trim() || null }
    await api.post<WorktimeDayRead>(path, body, { 'If-Match': String(presence.version), ...createKey.headers([path, body, presence.version]) })
    createKey.renew()
    onSaved()
  }

  return (
    <FormDialog
      opened
      onClose={onClose}
      title={t('shell.stamp.missing.title')}
      submitLabel={t('common.save')}
      cancelLabel={t('shell.stamp.missing.later')}
      submitting={submitting}
      onSubmit={() => (missing.guard() ? submit(send) : focus())}
    >
      <Stack gap="md" ref={ref}>
        <Text fz="sm">
          {t('shell.stamp.missing.question', {
            weekday: weekdayName(isoWeekday(day), locale, 'long'),
            day: formatDateOnly(day, locale),
            time: stampTime(startedAt),
          })}
        </Text>
        <EndFields day={day} form={form} onChange={setForm} required error={missing.error('end')} autoFocus />
        {ReasonField && <ReasonField value={reason} onChange={setReason} needed error={missing.error('reason')} />}
        <RefusalAlert refusal={refusal} reloadLabel={reloadLabel} onReload={onReload} />
      </Stack>
    </FormDialog>
  )
}
