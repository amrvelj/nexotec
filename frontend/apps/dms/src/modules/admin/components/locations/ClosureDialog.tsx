import { useId, useState } from 'react'
import { Radio, Select, SimpleGrid, Stack, Switch, TextInput } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { FormDialog } from '@nexotec/ui-kit'
import type { ClosureCreate, ClosureDayPart, ClosureKind, ClosureRead } from '../../../../api/types'
import { DateField } from '../../../../shared/DateField'
import { RefusalAlert } from '../../../../shared/RefusalAlert'
import { useFieldHint } from '../../../../shared/useFieldHint'
import { useFocusRefused } from '../../../../shared/useFocusRefused'
import { useMissingFields } from '../../../../shared/useMissingFields'
import { useSave } from '../../../../shared/useSave'
import { CLOSURE_KINDS, DAY_PARTS } from './closures'

/** One entry of the location's own closed days (KAN-1882). A field the kind forbids is not there: half a
 * day and «jedes Jahr» belong to an extra free day, which is one single day then. A new entry starts
 * without a kind, for the two cost the people different days. */
export function ClosureDialog({
  entry,
  onClose,
  onSave,
  onReload,
}: {
  entry: ClosureRead | null
  onClose: () => void
  onSave: (body: Required<ClosureCreate>) => Promise<void>
  onReload: () => void
}) {
  const { t } = useTranslation()
  const hint = useFieldHint()
  const yearlyHintId = useId()
  const [kind, setKind] = useState<ClosureKind | null>(entry?.kind ?? null)
  const [startsOn, setStartsOn] = useState(entry?.startsOn ?? '')
  const [endsOn, setEndsOn] = useState(entry?.endsOn ?? '')
  const [reason, setReason] = useState(entry?.reason ?? '')
  const [part, setPart] = useState<ClosureDayPart>(entry?.dayPart ?? 'whole')
  const [yearly, setYearly] = useState(entry?.everyYear ?? false)
  const { refusal, reloadLabel, submitting, submit } = useSave('locations.saveError')
  const { ref, focus } = useFocusRefused()

  const free = kind === 'extra_free_day'
  const oneDay = free && (part !== 'whole' || yearly)
  const missing = useMissingFields({
    kind: kind === null ? t('locations.holidays.missing.kind') : undefined,
    startsOn: startsOn === '' ? t(oneDay ? 'locations.holidays.missing.date' : 'locations.holidays.missing.startsOn') : undefined,
    endsOn: endsOn === '' && !free ? t('locations.holidays.missing.endsOn') : undefined,
    reason: reason.trim() === '' ? t('locations.holidays.missing.reason') : undefined,
  })

  return (
    <FormDialog
      opened
      onClose={onClose}
      title={t(entry ? 'locations.holidays.editClosure' : 'locations.holidays.addClosure')}
      submitLabel={t('common.save')}
      cancelLabel={t('common.cancel')}
      submitting={submitting}
      onSubmit={() => {
        if (!missing.guard() || kind === null) return focus()
        return submit(() =>
          onSave({
            kind,
            startsOn,
            endsOn: oneDay || endsOn === '' ? startsOn : endsOn,
            reason: reason.trim(),
            dayPart: free ? part : 'whole',
            everyYear: free && yearly,
          }),
        )
      }}
    >
      <Stack gap="sm" ref={ref}>
        <RefusalAlert refusal={refusal} reloadLabel={reloadLabel} onReload={onReload} />
        <Radio.Group
          label={t('locations.holidays.kind')}
          required
          value={kind}
          onChange={(value) => setKind(value as ClosureKind)}
          error={missing.error('kind')}
        >
          <Stack gap="xs" mt={4} mb={4}>
            {CLOSURE_KINDS.map((option) => (
              <Radio
                key={option}
                value={option}
                label={t(`locations.holidays.kinds.${option}`)}
                description={t(option === 'extra_free_day' ? 'locations.holidays.ownDaysHint' : 'locations.holidays.companyHolidaysHint')}
                error={missing.error('kind') !== undefined}
              />
            ))}
          </Stack>
        </Radio.Group>
        <TextInput
          label={t('locations.holidays.reason')}
          value={reason}
          onChange={(event) => setReason(event.currentTarget.value)}
          maxLength={200}
          error={missing.error('reason')}
          required
        />
        {free && (
          <>
            <Select
              label={t('locations.holidays.dayPart')}
              data={DAY_PARTS.map((value) => ({ value, label: t(`locations.holidays.dayParts.${value}`) }))}
              value={part}
              onChange={(value) => setPart((value as ClosureDayPart | null) ?? 'whole')}
              allowDeselect={false}
            />
            <Switch
              {...hint(t('locations.holidays.everyYear'), t('locations.holidays.everyYearHint'), { descriptionId: yearlyHintId })}
              checked={yearly}
              onChange={(event) => setYearly(event.currentTarget.checked)}
            />
          </>
        )}
        {oneDay ? (
          <DateField label={t('locations.holidays.date')} value={startsOn} onChange={setStartsOn} error={missing.error('startsOn')} required />
        ) : (
          <SimpleGrid cols={2}>
            <DateField label={t('locations.holidays.startsOn')} value={startsOn} onChange={setStartsOn} error={missing.error('startsOn')} required />
            <DateField
              {...(free ? hint(t('locations.holidays.endsOn'), t('locations.holidays.endsOnHint')) : { label: t('locations.holidays.endsOn') })}
              value={endsOn}
              onChange={setEndsOn}
              error={missing.error('endsOn')}
              required={!free}
            />
          </SimpleGrid>
        )}
      </Stack>
    </FormDialog>
  )
}
