import { useId, useState } from 'react'
import { Group, Radio, SimpleGrid, Stack, Switch, TextInput } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { FormDialog, NumberInput } from '@nexotec/ui-kit'
import type { AbsenceColour, WorktimeAbsenceCategoryRead, WorktimeAbsenceCategoryWrite } from '../../../../api/types'
import { useFieldHint } from '../../../../shared/useFieldHint'
import { useMissingFields } from '../../../../shared/useMissingFields'
import { useOptionalNumberEntry } from '../../../../shared/useOptionalNumberEntry'
import { RefusalAlert } from '../../../../shared/RefusalAlert'
import { useSave } from '../../../../shared/useSave'
import { CATEGORY_SWITCHES, COLOURS, LAST_PLACE, type CategorySwitch } from './absenceCategoryForm'
import { ColourSwatch } from './ColourSwatch'
import { useFocusRefused } from '../../../../shared/useFocusRefused'

const LANGUAGES = ['de', 'fr', 'it', 'en'] as const
const NAME_LENGTH = 80
// A new category is shown to nobody else until the manager says so.
const NEW_SWITCHES: Record<CategorySwitch, boolean> = {
  countsAsWorkingTime: true,
  takesHolidayDays: false,
  needsApproval: true,
  visibleToAll: false,
}

/** An absence category (FR-Z-15): its name with optional translations, its colour, its place and the
 * four switches. The PUT replaces the whole category; whether it is active is the row menu's. */
export function AbsenceCategoryDialog({
  entry,
  newPlace,
  onClose,
  onSave,
  onReload,
}: {
  entry: WorktimeAbsenceCategoryRead | null
  /** Where a new category stands in the list. */
  newPlace: number
  onClose: () => void
  onSave: (body: WorktimeAbsenceCategoryWrite) => Promise<void>
  onReload: () => void
}) {
  const { t } = useTranslation()
  const hint = useFieldHint()
  const hintId = useId()
  const [name, setName] = useState(entry?.name ?? '')
  const [translations, setTranslations] = useState<Record<string, string>>({ ...(entry?.nameTranslations ?? {}) })
  const [colour, setColour] = useState<AbsenceColour>(entry?.colour ?? 'grey')
  const [switches, setSwitches] = useState<Record<CategorySwitch, boolean>>(() =>
    entry
      ? {
          countsAsWorkingTime: entry.countsAsWorkingTime,
          takesHolidayDays: entry.takesHolidayDays,
          needsApproval: entry.needsApproval,
          visibleToAll: entry.visibleToAll,
        }
      : NEW_SWITCHES,
  )
  const [place, setPlace] = useState<number | string>(entry?.sortOrder ?? newPlace)
  const placeInput = useOptionalNumberEntry(place, setPlace, { whole: true })
  const { refusal, reloadLabel, submitting, submit } = useSave('workingTime.saveError')
  const { ref, focus } = useFocusRefused()
  // Left empty: where it stood.
  const placeValue = place === '' ? (entry?.sortOrder ?? newPlace) : Number(place)
  const missing = useMissingFields({
    name: name.trim() === '' ? t('workingTime.missing.name') : undefined,
    place: Number.isInteger(placeValue) ? undefined : t('common.wholeNumber'),
  })

  return (
    <FormDialog
      opened
      onClose={onClose}
      title={t(entry ? 'workingTime.categories.editTitle' : 'workingTime.categories.add')}
      submitLabel={t('common.save')}
      cancelLabel={t('common.cancel')}
      submitting={submitting}
      onSubmit={() => {
        if (!missing.guard()) return focus()
        return submit(() =>
          onSave({
            name: name.trim(),
            nameTranslations: Object.fromEntries(
              Object.entries(translations)
                .map(([language, text]) => [language, text.trim()])
                .filter(([, text]) => text !== ''),
            ),
            colour,
            ...switches,
            isActive: entry?.isActive ?? true,
            sortOrder: placeValue,
          }),
        )
      }}
    >
      <Stack gap="sm" ref={ref}>
        <RefusalAlert refusal={refusal} reloadLabel={reloadLabel} onReload={onReload} />
        <TextInput
          {...hint(t('workingTime.categories.name'), t('workingTime.categories.nameHint'))}
          required
          maxLength={NAME_LENGTH}
          value={name}
          onChange={(event) => setName(event.currentTarget.value)}
          error={missing.error('name')}
          data-autofocus
        />
        <SimpleGrid cols={2} spacing="sm">
          {LANGUAGES.map((language) => (
            <TextInput
              key={language}
              label={t('plannerResources.entryDialog.translation', { language: t(`plannerResources.languages.${language}`) })}
              maxLength={NAME_LENGTH}
              value={translations[language] ?? ''}
              onChange={(event) => {
                const text = event.currentTarget.value
                setTranslations((current) => ({ ...current, [language]: text }))
              }}
            />
          ))}
        </SimpleGrid>
        <Radio.Group
          label={t('workingTime.categories.colour')}
          value={colour}
          onChange={(value) => setColour(value as AbsenceColour)}
        >
          <Group gap="md" mt={4} mb={4}>
            {COLOURS.map((option) => (
              <Radio
                key={option}
                value={option}
                label={
                  <Group gap={6} wrap="nowrap" component="span">
                    <ColourSwatch colour={option} />
                    {t(`workingTime.categories.colours.${option}`)}
                  </Group>
                }
              />
            ))}
          </Group>
        </Radio.Group>
        {CATEGORY_SWITCHES.map((field) => (
          <Switch
            key={field}
            {...hint(t(`workingTime.categories.${field}`), t(`workingTime.categories.hints.${field}`), {
              descriptionId: `${hintId}-${field}`,
            })}
            checked={switches[field]}
            onChange={(event) => {
              const checked = event.currentTarget.checked
              setSwitches((current) => ({ ...current, [field]: checked }))
            }}
          />
        ))}
        <NumberInput
          {...hint(t('workingTime.categories.sortOrder'), t('workingTime.categories.sortOrderHint'))}
          min={0}
          max={LAST_PLACE}
          {...placeInput.field(missing.error('place'))}
        />
      </Stack>
    </FormDialog>
  )
}
