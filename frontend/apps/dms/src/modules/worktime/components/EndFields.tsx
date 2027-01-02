import { Checkbox, Stack } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { TimeField } from '../../../shared/DateField'
import { mayEndNextDay, type PresenceForm } from '../presenceForm'

/** «Gehen», and whether it was after midnight. */
export function EndFields({
  day,
  form,
  onChange,
  required,
  error,
  autoFocus = false,
}: {
  day: string
  form: PresenceForm
  onChange: (form: PresenceForm) => void
  required: boolean
  error: string | undefined
  autoFocus?: boolean
}) {
  const { t } = useTranslation()
  return (
    <Stack gap="xs">
      <TimeField
        label={t('shell.stamp.times.go')}
        required={required}
        value={form.end}
        onChange={(end) => onChange({ ...form, end })}
        error={error}
        data-autofocus={autoFocus || undefined}
      />
      {mayEndNextDay(day) && (
        <Checkbox
          label={t('shell.stamp.times.nextDay')}
          checked={form.endsNextDay}
          onChange={(event) => onChange({ ...form, endsNextDay: event.currentTarget.checked })}
        />
      )}
    </Stack>
  )
}
