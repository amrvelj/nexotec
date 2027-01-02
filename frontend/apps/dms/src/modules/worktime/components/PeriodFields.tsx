import { useId, useState } from 'react'
import { ActionIcon, Button, Chip, Group, Input, SegmentedControl, Stack, Switch, Text } from '@mantine/core'
import { X } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { toSwissLocale, type SupportedLanguage } from '../../../i18n'
import { DateField, TimeField } from '../../../shared/DateField'
import { weekdayName } from '../../../shared/format'
import { dayText } from '../dayText'
import { covers, isOneDay, WEEKDAYS, withFirstDay, type PeriodField, type PeriodForm } from '../period'

/** From, to, how long a day, and «Jede Woche» with its weekdays and the days left out (Z.05, FR-Z-15). */
export function PeriodFields({
  form,
  onChange,
  error,
}: {
  form: PeriodForm
  onChange: (form: PeriodForm) => void
  /** The sentence of a field that is missing or wrong, once a submit was refused. */
  error: (field: PeriodField) => string | undefined
}) {
  const { t, i18n } = useTranslation()
  const locale = toSwissLocale(i18n.language as SupportedLanguage)
  const weekdaysErrorId = useId()
  const [leftOut, setLeftOut] = useState('')
  const [leftOutError, setLeftOutError] = useState(false)
  const set = (changed: Partial<PeriodForm>) => onChange({ ...form, ...changed })
  const oneDay = isOneDay(form)

  const leaveOut = () => {
    // Outside the series it would take nothing away.
    if (!leftOut || !covers(form, leftOut)) return setLeftOutError(true)
    if (!form.excludedDays.includes(leftOut)) set({ excludedDays: [...form.excludedDays, leftOut].sort() })
    setLeftOut('')
    setLeftOutError(false)
  }

  return (
    <Stack gap="sm">
      <Group align="flex-start" gap="sm" wrap="wrap">
        <DateField
          label={t(oneDay ? 'worktime.dialog.day' : 'worktime.dialog.firstDay')}
          required
          flex="1 1 140px"
          value={form.firstDay}
          onChange={(day) => onChange(withFirstDay(form, day))}
          error={error('firstDay')}
        />
        {!oneDay && (
          <DateField
            label={t('worktime.dialog.lastDay')}
            required
            flex="1 1 140px"
            value={form.lastDay}
            min={form.firstDay || undefined}
            onChange={(lastDay) => set({ lastDay })}
            error={error('lastDay')}
          />
        )}
        <Input.Wrapper label={t('worktime.dialog.length')} labelElement="div">
          <SegmentedControl
            display="flex"
            aria-label={t('worktime.dialog.length')}
            value={form.length}
            onChange={(length) => set({ length: length as PeriodForm['length'] })}
            data={(['whole', 'half', 'hours'] as const).map((value) => ({ value, label: t(`worktime.dialog.lengths.${value}`) }))}
          />
        </Input.Wrapper>
      </Group>
      {form.length === 'half' && (
        <SegmentedControl
          aria-label={t('worktime.dialog.half')}
          style={{ alignSelf: 'flex-start' }}
          value={form.half}
          onChange={(half) => set({ half: half as PeriodForm['half'] })}
          data={(['morning', 'afternoon'] as const).map((value) => ({ value, label: t(`worktime.period.${value}`) }))}
        />
      )}
      {form.length === 'hours' && (
        <Group grow align="flex-start">
          <TimeField label={t('worktime.dialog.startsAt')} required value={form.startsAt} onChange={(startsAt) => set({ startsAt })} error={error('startsAt')} />
          <TimeField label={t('worktime.dialog.endsAt')} required value={form.endsAt} onChange={(endsAt) => set({ endsAt })} error={error('endsAt')} />
        </Group>
      )}
      <Switch label={t('worktime.dialog.weekly')} checked={form.weekly} onChange={(event) => set({ weekly: event.currentTarget.checked })} />
      {form.weekly && (
        <>
          <Input.Wrapper label={t('worktime.dialog.weekdays')} required labelElement="div">
            <Group
              gap={6}
              mt={4}
              role="group"
              aria-label={t('worktime.dialog.weekdays')}
              aria-describedby={error('weekdays') ? weekdaysErrorId : undefined}
            >
              {WEEKDAYS.map((weekday) => (
                <Chip
                  key={weekday}
                  size="xs"
                  variant="outline"
                  checked={form.weekdays.includes(weekday)}
                  onChange={(checked) => set({ weekdays: checked ? [...form.weekdays, weekday] : form.weekdays.filter((day) => day !== weekday) })}
                  aria-label={weekdayName(weekday, locale, 'long')}
                  data-refused={error('weekdays') ? '' : undefined}
                >
                  {weekdayName(weekday, locale)}
                </Chip>
              ))}
            </Group>
            {error('weekdays') && (
              <Text id={weekdaysErrorId} fz="xs" c="red" mt={4}>
                {error('weekdays')}
              </Text>
            )}
          </Input.Wrapper>
          <Group align="flex-start" gap="sm">
            <DateField
              label={t('worktime.dialog.leaveOut')}
              flex="0 1 200px"
              value={leftOut}
              onChange={(day) => {
                setLeftOut(day)
                setLeftOutError(false)
              }}
              error={leftOutError ? t('worktime.missing.leaveOut') : undefined}
            />
            <Button variant="default" mt={24} onClick={leaveOut}>
              {t('worktime.dialog.leaveOutAdd')}
            </Button>
          </Group>
        </>
      )}
      {form.excludedDays.length > 0 && (
        <Group gap="xs" component="ul" m={0} p={0} aria-label={t('worktime.dialog.leftOut')} style={{ listStyle: 'none' }}>
          {form.excludedDays.map((day) => (
            <Group key={day} gap={2} component="li" wrap="nowrap">
              <Text fz="sm">{t('worktime.period.without', { list: dayText(day, locale) })}</Text>
              <ActionIcon
                variant="subtle"
                color="gray"
                size="sm"
                aria-label={t('worktime.dialog.leaveOutUndo', { day: dayText(day, locale) })}
                onClick={() => set({ excludedDays: form.excludedDays.filter((other) => other !== day) })}
              >
                <X size={14} />
              </ActionIcon>
            </Group>
          ))}
        </Group>
      )}
    </Stack>
  )
}
