import { useId, useState } from 'react'
import { Stack, Switch, Text, TextInput } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { FormDialog } from '@nexotec/ui-kit'
import type { WorktimeTemplateRead, WorktimeTemplateWrite } from '../../../../api/types'
import { useFieldHint } from '../../../../shared/useFieldHint'
import { useMissingFields } from '../../../../shared/useMissingFields'
import { useSave } from '../../../../shared/useSave'
import { RefusalAlert } from '../../../../shared/RefusalAlert'
import { useFocusRefused } from '../../../../shared/useFocusRefused'
import { WeekFields } from './WeekFields'
import { daysToForm, formToDays } from './weekForm'

/** A pattern template (FR-Z-13): a name, the week or both weeks, whether the person stamps and
 * whether this is the Betrieb's full week. The PUT replaces the whole template. */
export function TemplateDialog({
  entry,
  onClose,
  onSave,
  onReload,
}: {
  entry: WorktimeTemplateRead | null
  onClose: () => void
  onSave: (body: WorktimeTemplateWrite) => Promise<void>
  onReload: () => void
}) {
  const { t } = useTranslation()
  const hint = useFieldHint()
  const stampsHintId = useId()
  const fullTimeHintId = useId()
  const [name, setName] = useState(entry?.name ?? '')
  const [weeks, setWeeks] = useState(() => daysToForm(entry?.days ?? []))
  const [twoWeeks, setTwoWeeks] = useState(entry?.twoWeeks ?? false)
  const [stamps, setStamps] = useState(entry?.stamps ?? true)
  const [fullTime, setFullTime] = useState(entry?.isFullTime ?? false)
  const { refusal, reloadLabel, submitting, submit } = useSave('workingTime.saveError')
  const { ref, focus } = useFocusRefused()

  const { days, invalid } = formToDays(weeks, twoWeeks)
  const missing = useMissingFields({
    name: name.trim() === '' ? t('workingTime.missing.name') : undefined,
    week: invalid.length > 0 ? t('workingTime.week.invalid', { day: t(`locations.hours.weekdays.${invalid[0].weekday}`) }) : undefined,
    fullTime: fullTime && days.length === 0 && invalid.length === 0 ? t('apiRefusal.reasons.worktime_full_week_empty') : undefined,
  })

  return (
    <FormDialog
      opened
      size="lg"
      onClose={onClose}
      title={t(entry ? 'workingTime.templates.editTitle' : 'workingTime.templates.add')}
      submitLabel={t('common.save')}
      cancelLabel={t('common.cancel')}
      submitting={submitting}
      onSubmit={() => {
        if (!missing.guard()) return focus()
        return submit(() => onSave({ name: name.trim(), stamps, twoWeeks, isFullTime: fullTime, days }))
      }}
    >
      <Stack gap="md" ref={ref}>
        <TextInput
          label={t('workingTime.templates.name')}
          required
          maxLength={100}
          value={name}
          onChange={(event) => setName(event.currentTarget.value)}
          error={missing.error('name')}
          data-autofocus
        />
        <WeekFields
          weeks={weeks}
          onChange={setWeeks}
          twoWeeks={twoWeeks}
          onTwoWeeksChange={setTwoWeeks}
          invalid={missing.shown ? invalid : []}
        />
        <Switch
          {...hint(t('workingTime.stamps'), t('workingTime.stampsHint'), { descriptionId: stampsHintId })}
          checked={stamps}
          onChange={(event) => setStamps(event.currentTarget.checked)}
        />
        <div>
          <Switch
            {...hint(t('workingTime.templates.fullTime'), t('workingTime.templates.fullTimeHint'), { descriptionId: fullTimeHintId })}
            checked={fullTime}
            onChange={(event) => setFullTime(event.currentTarget.checked)}
            data-refused={missing.error('fullTime') ? '' : undefined}
          />
          {missing.error('fullTime') && (
            <Text fz="xs" c="red" mt={4}>
              {missing.error('fullTime')}
            </Text>
          )}
        </div>
        {/* Beside «Speichern»: the dialog is longer than the window. */}
        <RefusalAlert refusal={refusal} reloadLabel={reloadLabel} onReload={onReload} />
      </Stack>
    </FormDialog>
  )
}
