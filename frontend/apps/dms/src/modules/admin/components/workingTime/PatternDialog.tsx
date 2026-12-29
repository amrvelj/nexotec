import { useId, useState } from 'react'
import { Select, Stack, Switch, Text } from '@mantine/core'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { FormDialog } from '@nexotec/ui-kit'
import type { WorktimePatternRead, WorktimePatternWrite } from '../../../../api/types'
import { toSwissLocale, type SupportedLanguage } from '../../../../i18n'
import { DateField } from '../../../../shared/DateField'
import { formatDateOnly } from '../../../../shared/format'
import { useFieldHint } from '../../../../shared/useFieldHint'
import { useMissingFields } from '../../../../shared/useMissingFields'
import { RefusalAlert } from '../../../../shared/RefusalAlert'
import { useSave } from '../../../../shared/useSave'
import { useFocusRefused } from '../../../../shared/useFocusRefused'
import { WeekFields } from './WeekFields'
import { daysToForm, formToDays, mondayOf, shiftedDay } from './weekForm'
import { templatesQuery } from './workingTimeQueries'

/**
 * A person's working pattern (FR-Z-12, FR-Z-13): the day it starts, a template to fill the week from
 * with one pick, the week or both weeks, and whether the person stamps. A further one starts from the
 * person's latest; the PUT replaces the whole pattern.
 */
export function PatternDialog({
  dealershipId,
  entry,
  patterns,
  today,
  onClose,
  onSave,
  onReload,
}: {
  dealershipId: string
  /** The pattern to change; null for a further one. */
  entry: WorktimePatternRead | null
  /** All of the person's, the latest first. */
  patterns: readonly WorktimePatternRead[]
  /** The Betrieb's day, the one the server measures «today or later» with. */
  today: string
  onClose: () => void
  onSave: (body: WorktimePatternWrite) => Promise<void>
  onReload: () => void
}) {
  const { t, i18n } = useTranslation()
  const locale = toSwissLocale(i18n.language as SupportedLanguage)
  const hint = useFieldHint()
  const stampsHintId = useId()
  const templates = useQuery(templatesQuery(dealershipId))
  const source = entry ?? patterns[0]
  const others = patterns.filter((pattern) => pattern.id !== entry?.id)
  const [validFrom, setValidFrom] = useState(entry?.validFrom ?? (patterns.length === 0 ? today : ''))
  // Untouched, the template is the one the week was copied from, as long as there is one of its name.
  const [picked, setPicked] = useState<{ id: string | null } | null>(null)
  const [weeks, setWeeks] = useState(() => daysToForm(source?.days ?? []))
  const [twoWeeks, setTwoWeeks] = useState(source?.twoWeeks ?? false)
  const [stamps, setStamps] = useState(source?.stamps ?? true)
  const { refusal, reloadLabel, submitting, submit } = useSave('workingTime.saveError')
  const { ref, focus } = useFocusRefused()

  const items = templates.data?.items ?? []
  const templateId = picked ? picked.id : (items.find((item) => item.name === source?.templateName)?.id ?? null)
  const pickTemplate = (id: string | null) => {
    setPicked({ id })
    const template = items.find((item) => item.id === id)
    if (!template) return
    setWeeks(daysToForm(template.days))
    setTwoWeeks(template.twoWeeks)
    setStamps(template.stamps)
  }

  const { days, invalid } = formToDays(weeks, twoWeeks)
  const missing = useMissingFields({
    validFrom:
      validFrom === ''
        ? t('workingTime.missing.validFrom')
        : others.some((pattern) => pattern.validFrom === validFrom)
          ? t('apiRefusal.reasons.worktime_pattern_date_taken')
          : others.length > 0 && validFrom < today
            ? t('apiRefusal.reasons.worktime_pattern_starts_before_today')
            : undefined,
    week: invalid.length > 0 ? t('workingTime.week.invalid', { day: t(`locations.hours.weekdays.${invalid[0].weekday}`) }) : undefined,
  })
  const next = others
    .map((pattern) => pattern.validFrom)
    .filter((day) => validFrom !== '' && day > validFrom)
    .sort()[0]

  return (
    <FormDialog
      opened
      size="lg"
      onClose={onClose}
      title={t(entry ? 'workingTime.person.dialog.edit' : patterns.length > 0 ? 'workingTime.person.dialog.add' : 'workingTime.person.dialog.first')}
      submitLabel={t('common.save')}
      cancelLabel={t('common.cancel')}
      submitting={submitting}
      onSubmit={() => {
        if (!missing.guard()) return focus()
        return submit(() => onSave({ validFrom, stamps, twoWeeks, templateId, days }))
      }}
    >
      <Stack gap="md" ref={ref}>
        <div>
          <DateField
            label={t('workingTime.person.dialog.validFrom')}
            required
            w={200}
            value={validFrom}
            onChange={setValidFrom}
            error={missing.error('validFrom')}
            data-autofocus
          />
          {next && (
            <Text fz="xs" c="dimmed" mt={4}>
              {t('workingTime.person.dialog.untilNext', { date: formatDateOnly(shiftedDay(next, -1), locale) })}
            </Text>
          )}
        </div>
        {items.length > 0 && (
          <Select
            {...hint(t('workingTime.person.dialog.template'), t('workingTime.person.dialog.templateHint'))}
            data={items.map((item) => ({ value: item.id, label: item.name }))}
            value={templateId}
            onChange={pickTemplate}
            placeholder={source?.templateName ?? t('workingTime.person.dialog.noTemplate')}
            // A changed pattern keeps the name it has: there is no way to take it off again.
            clearable={!entry}
            allowDeselect={false}
          />
        )}
        <WeekFields
          weeks={weeks}
          onChange={setWeeks}
          twoWeeks={twoWeeks}
          onTwoWeeksChange={setTwoWeeks}
          invalid={missing.shown ? invalid : []}
        />
        {twoWeeks && validFrom !== '' && (
          <Text fz="sm" c="dimmed">
            {t('workingTime.person.dialog.weekOne', { date: formatDateOnly(mondayOf(validFrom), locale) })}
          </Text>
        )}
        <Switch
          {...hint(t('workingTime.stamps'), t('workingTime.stampsHint'), { descriptionId: stampsHintId })}
          checked={stamps}
          onChange={(event) => setStamps(event.currentTarget.checked)}
        />
        {/* Beside «Speichern»: the dialog is longer than the window. */}
        <RefusalAlert refusal={refusal} reloadLabel={reloadLabel} onReload={onReload} />
      </Stack>
    </FormDialog>
  )
}
