import { useState } from 'react'
import { Stack, Text } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { FormDialog } from '@nexotec/ui-kit'
import { api } from '../../../api/client'
import type { WorktimeDayRead, WorktimePresenceWrite } from '../../../api/types'
import { toSwissLocale, type SupportedLanguage } from '../../../i18n'
import { TimeField } from '../../../shared/DateField'
import { RefusalAlert } from '../../../shared/RefusalAlert'
import { useFocusRefused } from '../../../shared/useFocusRefused'
import { useIdempotencyKey } from '../../../shared/useIdempotencyKey'
import { useMissingFields } from '../../../shared/useMissingFields'
import { useSave } from '../../../shared/useSave'
import { zurichToday } from '../../../shared/zurichTime'
import { personPresencesPath } from '../dayQueries'
import { dayText } from '../dayText'
import { EMPTY_PRESENCE, formToTimes, presenceProblems, reasonProblem } from '../presenceForm'
import { EndFields } from './EndFields'
import { ReasonField } from './ReasonField'

/** «Zeit nachtragen»: a presence nobody stamped. Today it may still run, so its end may be left out. */
export function AddPresenceDialog({
  dealershipId,
  userId,
  day,
  onClose,
  onSaved,
  onReload,
}: {
  dealershipId: string
  userId: string
  day: WorktimeDayRead
  onClose: () => void
  onSaved: () => void
  onReload: () => void
}) {
  const { t, i18n } = useTranslation()
  const locale = toSwissLocale(i18n.language as SupportedLanguage)
  const [form, setForm] = useState(EMPTY_PRESENCE)
  const [reason, setReason] = useState('')
  const { refusal, reloadLabel, submitting, submit } = useSave('worktime.saveError')
  const { ref, focus } = useFocusRefused()
  const createKey = useIdempotencyKey()
  const isToday = day.day === zurichToday()
  const problems = presenceProblems(t, form, day.day, { endNeeded: !isToday })
  const missing = useMissingFields({ start: problems.start, end: problems.end, reason: reasonProblem(t, reason, day.may.addNeedsReason) })

  const send = async () => {
    const path = personPresencesPath(dealershipId, userId)
    const body: WorktimePresenceWrite = { ...formToTimes(form, day.day), reason: reason.trim() || null }
    await api.post<WorktimeDayRead>(path, body, createKey.headers([path, body]))
    createKey.renew()
    onSaved()
  }

  return (
    <FormDialog
      opened
      onClose={onClose}
      title={t('worktime.days.addTitle', { day: dayText(day.day, locale) })}
      submitLabel={t('worktime.days.add')}
      cancelLabel={t('common.cancel')}
      submitting={submitting}
      onSubmit={() => (missing.guard() ? submit(send) : focus())}
    >
      <Stack gap="md" ref={ref}>
        <TimeField
          label={t('shell.stamp.times.come')}
          required
          value={form.start}
          onChange={(start) => setForm({ ...form, start })}
          error={missing.error('start')}
        />
        <EndFields day={day.day} form={form} onChange={setForm} required={!isToday} error={missing.error('end')} />
        {isToday && (
          <Text fz="sm" c="dimmed">
            {t('worktime.days.stillHere')}
          </Text>
        )}
        <ReasonField value={reason} onChange={setReason} needed={day.may.addNeedsReason} error={missing.error('reason')} />
        <RefusalAlert refusal={refusal} reloadLabel={reloadLabel} onReload={onReload} />
      </Stack>
    </FormDialog>
  )
}
