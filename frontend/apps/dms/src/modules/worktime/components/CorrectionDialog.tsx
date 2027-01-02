import { useState } from 'react'
import { Radio, Stack, Text } from '@mantine/core'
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
import { correctionsPath } from '../dayQueries'
import { timesText } from '../days'
import { dayText } from '../dayText'
import { formToTimes, presenceProblems, presenceToForm, reasonProblem } from '../presenceForm'
import { EndFields } from './EndFields'
import { ReasonField } from './ReasonField'

/** «Korrigieren» (FR-Z-06): other times for one presence of the day. The old ones are kept; which presences may be
 * corrected, and whether it needs a reason, the day says (`may`). */
export function CorrectionDialog({
  dealershipId,
  day,
  onClose,
  onSaved,
  onReload,
}: {
  dealershipId: string
  day: WorktimeDayRead
  onClose: () => void
  onSaved: () => void
  onReload: () => void
}) {
  const { t, i18n } = useTranslation()
  const locale = toSwissLocale(i18n.language as SupportedLanguage)
  const [choices] = useState(() => day.presences.filter((presence) => presence.may.correct))
  const [presence, setPresence] = useState(choices[0])
  const [form, setForm] = useState(() => presenceToForm(presence))
  const [reason, setReason] = useState('')
  const { refusal, reloadLabel, submitting, submit } = useSave('worktime.saveError')
  const { ref, focus } = useFocusRefused()
  const createKey = useIdempotencyKey()

  const shown = presenceToForm(presence)
  const unchanged = shown.start === form.start && shown.end === form.end && shown.endsNextDay === form.endsNextDay
  // Only who is still here has no end to give.
  const endNeeded = presence.endedAt !== null || presence.endMissing
  const problems = presenceProblems(t, form, day.day, { endNeeded })
  const missing = useMissingFields({
    start: problems.start ?? (unchanged && !problems.end ? t('common.noChanges') : undefined),
    end: problems.end,
    reason: reasonProblem(t, reason, presence.may.correctNeedsReason),
  })

  const send = async () => {
    const path = correctionsPath(dealershipId, presence.id)
    const body: WorktimePresenceWrite = { ...formToTimes(form, day.day, presence), reason: reason.trim() || null }
    await api.post<WorktimeDayRead>(path, body, { 'If-Match': String(presence.version), ...createKey.headers([path, body, presence.version]) })
    createKey.renew()
    onSaved()
  }

  return (
    <FormDialog
      opened
      onClose={onClose}
      title={t('worktime.days.correctTitle', { day: dayText(day.day, locale) })}
      submitLabel={t('common.save')}
      cancelLabel={t('common.cancel')}
      submitting={submitting}
      onSubmit={() => (missing.guard() ? submit(send) : focus())}
    >
      <Stack gap="md" ref={ref}>
        {choices.length > 1 && (
          <Radio.Group
            label={t('worktime.days.which')}
            value={presence.id}
            onChange={(id) => {
              const picked = choices.find((choice) => choice.id === id)!
              setPresence(picked)
              setForm(presenceToForm(picked))
            }}
          >
            <Stack gap="xs" mt="xs">
              {choices.map((choice) => (
                <Radio key={choice.id} value={choice.id} label={timesText(t, choice.startedAt, choice.endedAt, locale)} />
              ))}
            </Stack>
          </Radio.Group>
        )}
        <TimeField
          label={t('shell.stamp.times.come')}
          required
          value={form.start}
          onChange={(start) => setForm({ ...form, start })}
          error={missing.error('start')}
        />
        <EndFields day={day.day} form={form} onChange={setForm} required={endNeeded} error={missing.error('end')} />
        <ReasonField value={reason} onChange={setReason} needed={presence.may.correctNeedsReason} error={missing.error('reason')} />
        <Text fz="sm" c="dimmed">
          {t('worktime.days.oldTimeKept')}
        </Text>
        <RefusalAlert refusal={refusal} reloadLabel={reloadLabel} onReload={onReload} />
      </Stack>
    </FormDialog>
  )
}
