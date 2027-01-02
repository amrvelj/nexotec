import { useState } from 'react'
import { Alert, Group, Radio, Select, Skeleton, Stack, Text } from '@mantine/core'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { FormDialog } from '@nexotec/ui-kit'
import { api } from '../../../api/client'
import type { WorktimeAbsenceRead, WorktimeAbsenceWrite } from '../../../api/types'
import { toSwissLocale, type SupportedLanguage } from '../../../i18n'
import { apiRefusalText } from '../../../shared/apiRefusal'
import { TimeField } from '../../../shared/DateField'
import { entryName } from '../../../shared/displayNames'
import { wallClockIn } from '../../../shared/format'
import { RefusalAlert } from '../../../shared/RefusalAlert'
import { useFocusRefused } from '../../../shared/useFocusRefused'
import { useIdempotencyKey } from '../../../shared/useIdempotencyKey'
import { useMissingFields } from '../../../shared/useMissingFields'
import { useSave } from '../../../shared/useSave'
import { choicesQuery, patternsQuery, personAbsencesPath } from '../absenceQueries'
import { dayText } from '../dayText'
import { EMPTY_PERIOD, formToPeriod, periodProblems, type PeriodForm } from '../period'
import { workEndOn } from '../workEnd'

/**
 * «Krank melden» (Z.13): away today, the whole day or from now on. It asks nothing about the illness, not
 * even for a note (Z-RULE-4). Which kind it is, the server says (`isSickness`), whatever the Betrieb calls
 * it; where the Betrieb no longer offers one, the person chooses.
 */
export function SickReportDialog({
  dealershipId,
  userId,
  onClose,
  onSaved,
  onReload,
}: {
  dealershipId: string
  userId: string
  onClose: () => void
  onSaved: () => void
  onReload: () => void
}) {
  const { t, i18n } = useTranslation()
  // The Betrieb's day and time, whatever the phone's clock is set to; as they were when the dialog opened.
  const [now] = useState(() => wallClockIn(new Date(), 'Europe/Zurich'))
  const [length, setLength] = useState<'whole' | 'rest'>('whole')
  const [startsAt, setStartsAt] = useState(now.time)
  // Null until it is entered: the end of today's work, as soon as it is known.
  const [endEntered, setEndEntered] = useState<string | null>(null)
  const [picked, setPicked] = useState<string | null>(null)
  const { refusal, reloadLabel, submitting, submit } = useSave('worktime.saveError')
  const { ref, focus } = useFocusRefused()
  const createKey = useIdempotencyKey()

  const choices = useQuery(choicesQuery(dealershipId))
  const patterns = useQuery(patternsQuery(dealershipId, userId))
  const kinds = choices.data?.items ?? []
  const sickness = kinds.find((choice) => choice.isSickness)
  const kind = sickness ?? kinds.find((choice) => choice.id === picked)

  const workEnd = workEndOn(patterns.data, now.date)
  const form: PeriodForm = {
    ...EMPTY_PERIOD,
    firstDay: now.date,
    lastDay: now.date,
    length: length === 'whole' ? 'whole' : 'hours',
    startsAt,
    endsAt: endEntered ?? (workEnd > now.time ? workEnd : ''),
  }
  const problems = periodProblems(form)
  const sentence = (field: 'startsAt' | 'endsAt') => (problems[field] ? t(`worktime.missing.${problems[field]}`) : undefined)
  const missing = useMissingFields({
    category: kind ? undefined : t('worktime.missing.category'),
    startsAt: sentence('startsAt'),
    endsAt: sentence('endsAt'),
  })

  const send = async () => {
    const body: WorktimeAbsenceWrite = { ...formToPeriod(form), categoryId: kind!.id, note: null }
    const path = personAbsencesPath(dealershipId, userId)
    await api.post<WorktimeAbsenceRead>(path, body, createKey.headers([path, body]))
    createKey.renew()
    onSaved()
  }

  return (
    <FormDialog
      opened
      onClose={onClose}
      title={t('worktime.sick.report')}
      submitLabel={t('worktime.sick.report')}
      cancelLabel={t('common.cancel')}
      submitting={submitting}
      onSubmit={() => (missing.guard() ? submit(send) : focus())}
    >
      <Stack gap="md" ref={ref}>
        <Text fw={600}>{dayText(now.date, toSwissLocale(i18n.language as SupportedLanguage))}</Text>
        {choices.isLoading && <Skeleton height={36} />}
        {choices.isError && (
          <Alert color="red" role="alert">
            {apiRefusalText(t, choices.error, 'worktime.loadError')}
          </Alert>
        )}
        {choices.data && !sickness && (
          <Select
            label={t('worktime.dialog.category')}
            required
            data={kinds.map((choice) => ({ value: choice.id, label: entryName(choice, i18n.language) }))}
            value={picked}
            onChange={setPicked}
            error={missing.error('category')}
          />
        )}
        <Radio.Group label={t('worktime.sick.how')} value={length} onChange={(value) => setLength(value as 'whole' | 'rest')}>
          <Stack gap="sm" mt="xs">
            <Radio value="whole" label={t('worktime.sick.length.whole')} />
            <Radio value="rest" label={t('worktime.sick.length.rest')} />
          </Stack>
        </Radio.Group>
        {length === 'rest' && (
          <Group grow align="flex-start">
            <TimeField label={t('worktime.dialog.startsAt')} required value={form.startsAt} onChange={setStartsAt} error={missing.error('startsAt')} />
            <TimeField label={t('worktime.dialog.endsAt')} required value={form.endsAt} onChange={setEndEntered} error={missing.error('endsAt')} />
          </Group>
        )}
        <Text fz="sm" c="dimmed">
          {kind && `${t(kind.needsApproval ? 'worktime.sick.needsApproval' : 'worktime.dialog.enteredAtOnce')} `}
          {t('worktime.sick.longer')}
        </Text>
        <RefusalAlert refusal={refusal} reloadLabel={reloadLabel} onReload={onReload} />
      </Stack>
    </FormDialog>
  )
}
