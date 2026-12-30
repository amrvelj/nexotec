import { useState } from 'react'
import { Alert, Button, Checkbox, Group, Skeleton, Stack, Text } from '@mantine/core'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { FormDialog } from '@nexotec/ui-kit'
import { api } from '../../../../api/client'
import type { ClosureRead } from '../../../../api/types'
import { toSwissLocale, type SupportedLanguage } from '../../../../i18n'
import { apiRefusalText } from '../../../../shared/apiRefusal'
import { RefusalAlert } from '../../../../shared/RefusalAlert'
import { useSave } from '../../../../shared/useSave'
import { closureDays, closureHolidaysPath, closureHolidaysQuery, closuresPath, enteredHolidays } from './closures'

/** Removes a closure, and asks whether the people's holidays entered from it go too. They go first: a
 * removal that fails then leaves the closure, from which they can be entered again. */
export function RemoveClosureDialog({
  dealershipId,
  closure,
  entersHolidays,
  onClose,
  onReload,
  onRemoved,
}: {
  dealershipId: string
  closure: ClosureRead
  /** The reader is the Betrieb's manager; Nexotec staff learn nothing of the people. */
  entersHolidays: boolean
  onClose: () => void
  onReload: () => void
  onRemoved: () => Promise<void>
}) {
  const { t, i18n } = useTranslation()
  const company = closure.kind === 'company_holidays'
  const asks = company && entersHolidays
  const holidays = useQuery({ ...closureHolidaysQuery(dealershipId, closure.id), enabled: asks })
  const [withHolidays, setWithHolidays] = useState(true)
  const { refusal, reloadLabel, submitting, submit } = useSave('locations.saveError')
  // Never an answer from before: whose holidays are entered decides what is asked.
  const known = !asks || (holidays.isSuccess && !holidays.isFetching)
  const { removable, staying } = enteredHolidays(holidays.data?.people ?? [])

  return (
    <FormDialog
      opened
      destructive
      onClose={onClose}
      title={t('locations.holidays.remove.title')}
      submitLabel={t('locations.holidays.remove.action')}
      cancelLabel={t('common.cancel')}
      submitting={submitting}
      onSubmit={() => {
        if (!known) return
        return submit(async () => {
          if (removable.length > 0 && withHolidays) await api.post(`${closureHolidaysPath(dealershipId, closure.id)}/withdrawal`)
          await api.delete<void>(`${closuresPath(dealershipId, closure.locationId)}/${closure.id}`, { 'If-Match': String(closure.version) })
          await onRemoved()
        })
      }}
    >
      <Stack gap="sm">
        <RefusalAlert refusal={refusal} reloadLabel={reloadLabel} onReload={onReload} />
        <Text fz="sm">
          {t('locations.holidays.remove.body', {
            name: closure.reason,
            period: closureDays(closure, t, toSwissLocale(i18n.language as SupportedLanguage)),
          })}
        </Text>
        {company && !entersHolidays && <Text fz="sm">{t('locations.holidays.remove.staff')}</Text>}
        {asks && holidays.isError && !holidays.isFetching && (
          <Alert color="red" role="alert">
            <Group justify="space-between" wrap="nowrap">
              <Text fz="sm">{apiRefusalText(t, holidays.error, 'locations.holidays.people.loadError')}</Text>
              <Button size="compact-xs" variant="light" onClick={() => void holidays.refetch()}>
                {t('common.retry')}
              </Button>
            </Group>
          </Alert>
        )}
        {asks && holidays.isFetching && !submitting && <Skeleton height={24} />}
        {known && removable.length > 0 && (
          <Checkbox
            label={t('locations.holidays.remove.withHolidays', { count: removable.length })}
            checked={withHolidays}
            onChange={(event) => setWithHolidays(event.currentTarget.checked)}
          />
        )}
        {known && staying.length > 0 && (
          <Text fz="sm">{t('locations.holidays.remove.stay', { names: staying.map((person) => person.userLabel).join(', ') })}</Text>
        )}
      </Stack>
    </FormDialog>
  )
}
