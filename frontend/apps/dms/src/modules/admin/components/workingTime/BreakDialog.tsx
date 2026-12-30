import { useId, useState } from 'react'
import { Chip, Group, Input, Select, Stack, Switch, Text, TextInput } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { FormDialog } from '@nexotec/ui-kit'
import type { LocationRead, WorktimeBreakRead, WorktimeBreakWrite } from '../../../../api/types'
import { TimeField } from '../../../../shared/DateField'
import { useFieldHint } from '../../../../shared/useFieldHint'
import { useMissingFields } from '../../../../shared/useMissingFields'
import { useSave } from '../../../../shared/useSave'
import { RefusalAlert } from '../../../../shared/RefusalAlert'
import { useFocusRefused } from '../../../../shared/useFocusRefused'
import { hhmm, WEEKDAYS } from './weekForm'

const EVERYWHERE = 'all'

/** A fixed break (FR-Z-08): name, from, to, weekdays, one location or all, and whether it counts as
 * working time. The PUT replaces the whole break, so every field is always sent. */
export function BreakDialog({
  entry,
  locations,
  onClose,
  onSave,
  onReload,
}: {
  entry: WorktimeBreakRead | null
  /** The Betrieb's active locations. */
  locations: LocationRead[]
  onClose: () => void
  onSave: (body: WorktimeBreakWrite) => Promise<void>
  onReload: () => void
}) {
  const { t } = useTranslation()
  const hint = useFieldHint()
  const countsHintId = useId()
  const weekdaysErrorId = useId()
  const [name, setName] = useState(entry?.name ?? '')
  const [startsAt, setStartsAt] = useState(hhmm(entry?.startsAt))
  const [endsAt, setEndsAt] = useState(hhmm(entry?.endsAt))
  const [weekdays, setWeekdays] = useState<number[]>(entry?.weekdays ?? [1, 2, 3, 4, 5])
  const [locationId, setLocationId] = useState(entry?.locationId ?? EVERYWHERE)
  const [counts, setCounts] = useState(entry?.countsAsWorkingTime ?? false)
  const { refusal, reloadLabel, submitting, submit } = useSave('workingTime.saveError')
  const { ref, focus } = useFocusRefused()

  const missing = useMissingFields({
    name: name.trim() === '' ? t('workingTime.missing.name') : undefined,
    startsAt: startsAt === '' ? t('workingTime.missing.startsAt') : undefined,
    endsAt:
      endsAt === ''
        ? t('workingTime.missing.endsAt')
        : startsAt !== '' && endsAt <= startsAt
          ? t('workingTime.missing.endsBeforeStart')
          : undefined,
    weekdays: weekdays.length === 0 ? t('workingTime.missing.weekdays') : undefined,
  })

  const locationOptions = [
    { value: EVERYWHERE, label: t('workingTime.breaks.everywhere') },
    ...locations.map((location) => ({ value: location.id, label: location.name })),
  ]
  // A deactivated location the break is still entered for stays selectable as it is.
  if (entry?.locationId && !locations.some((location) => location.id === entry.locationId)) {
    locationOptions.push({ value: entry.locationId, label: entry.locationLabel ?? '' })
  }

  return (
    <FormDialog
      opened
      onClose={onClose}
      title={t(entry ? 'workingTime.breaks.editTitle' : 'workingTime.breaks.add')}
      submitLabel={t('common.save')}
      cancelLabel={t('common.cancel')}
      submitting={submitting}
      onSubmit={() => {
        if (!missing.guard()) return focus()
        return submit(() =>
          onSave({
            name: name.trim(),
            startsAt,
            endsAt,
            weekdays: [...weekdays].sort((a, b) => a - b),
            locationId: locationId === EVERYWHERE ? null : locationId,
            countsAsWorkingTime: counts,
          }),
        )
      }}
    >
      <Stack gap="sm" ref={ref}>
        <RefusalAlert refusal={refusal} reloadLabel={reloadLabel} onReload={onReload} />
        <TextInput
          label={t('workingTime.breaks.name')}
          required
          maxLength={100}
          value={name}
          onChange={(event) => setName(event.currentTarget.value)}
          error={missing.error('name')}
          data-autofocus
        />
        <Group grow align="flex-start">
          <TimeField label={t('workingTime.startsAt')} required value={startsAt} onChange={setStartsAt} error={missing.error('startsAt')} />
          <TimeField label={t('workingTime.endsAt')} required value={endsAt} onChange={setEndsAt} error={missing.error('endsAt')} />
        </Group>
        <Input.Wrapper label={t('workingTime.breaks.weekdays')} required labelElement="div">
          <Group
            gap={6}
            mt={4}
            role="group"
            aria-label={t('workingTime.breaks.weekdays')}
            aria-describedby={missing.error('weekdays') ? weekdaysErrorId : undefined}
          >
            {WEEKDAYS.map((weekday) => (
              <Chip
                key={weekday}
                size="xs"
                checked={weekdays.includes(weekday)}
                onChange={(checked) => setWeekdays((held) => (checked ? [...held, weekday] : held.filter((day) => day !== weekday)))}
                aria-label={t(`locations.hours.weekdays.${weekday}`)}
                data-refused={missing.error('weekdays') ? '' : undefined}
              >
                {t(`workingTime.weekdaysShort.${weekday}`)}
              </Chip>
            ))}
          </Group>
          {missing.error('weekdays') && (
            <Text id={weekdaysErrorId} fz="xs" c="red" mt={4}>
              {missing.error('weekdays')}
            </Text>
          )}
        </Input.Wrapper>
        <Select
          label={t('workingTime.breaks.location')}
          data={locationOptions}
          value={locationId}
          onChange={(value) => setLocationId(value ?? EVERYWHERE)}
          allowDeselect={false}
        />
        <Switch
          {...hint(t('workingTime.breaks.counts'), t('workingTime.breaks.countsHint'), { descriptionId: countsHintId })}
          checked={counts}
          onChange={(event) => setCounts(event.currentTarget.checked)}
        />
      </Stack>
    </FormDialog>
  )
}
