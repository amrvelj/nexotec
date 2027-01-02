import { useState } from 'react'
import { Alert, Button, Checkbox, Group, Skeleton, Stack, Text } from '@mantine/core'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { FormDialog } from '@nexotec/ui-kit'
import { api, ApiError } from '../../../../api/client'
import type { ClosureRead } from '../../../../api/types'
import { toSwissLocale, type SupportedLanguage } from '../../../../i18n'
import { apiRefusalText } from '../../../../shared/apiRefusal'
import { RefusalAlert } from '../../../../shared/RefusalAlert'
import { useSave } from '../../../../shared/useSave'
import { closureDays, closureHolidaysPath, closureHolidaysQuery, closuresPath, enteredHolidays, retryUnlessNotFound } from './closures'

/** Removes a closure, and asks whether the people's holidays entered from it go too. They go first: a
 * removal that fails then leaves the closure, from which they can be entered again, and the dialog says
 * so. A free day is asked about too: it may have been Betriebsferien with holidays still entered (KAN-1918). */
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
  const asks = entersHolidays
  const holidays = useQuery({ ...closureHolidaysQuery(dealershipId, closure.id), enabled: asks, ...(company ? {} : { retry: retryUnlessNotFound }) })
  // A free day with no holidays entered from it is no closure of holidays: the server's 404 says «nobody».
  const nobody = !company && holidays.error instanceof ApiError && holidays.error.status === 404
  const [withHolidays, setWithHolidays] = useState(true)
  // The holidays went, the closure did not: they are not withdrawn twice, and the refusal says they are gone.
  const [withdrawn, setWithdrawn] = useState(false)
  const { refusal, reloadLabel, submitting, submit } = useSave('locations.saveError')
  // Never an answer from before: whose holidays are entered decides what is asked.
  const known = !asks || ((holidays.isSuccess || nobody) && !holidays.isFetching)
  const entered = enteredHolidays(nobody ? [] : (holidays.data?.people ?? []))
  // After the withdrawal nothing is left to withdraw; whose holidays stay is still said.
  const removable = withdrawn ? [] : entered.removable
  const staying = entered.staying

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
          if (removable.length > 0 && withHolidays) {
            await api.post(`${closureHolidaysPath(dealershipId, closure.id)}/withdrawal`)
            setWithdrawn(true)
          }
          await api.delete<void>(`${closuresPath(dealershipId, closure.locationId)}/${closure.id}`, { 'If-Match': String(closure.version) })
          await onRemoved()
        })
      }}
    >
      <Stack gap="sm">
        <RefusalAlert refusal={refusal} reloadLabel={reloadLabel} onReload={onReload} />
        {refusal && withdrawn && <Text fz="sm">{t(company ? 'locations.holidays.remove.withdrawnAnyway' : 'locations.holidays.remove.withdrawnFreeDay')}</Text>}
        <Text fz="sm">
          {t('locations.holidays.remove.body', {
            name: closure.reason,
            period: closureDays(closure, t, toSwissLocale(i18n.language as SupportedLanguage)),
          })}
        </Text>
        {company && !entersHolidays && <Text fz="sm">{t('locations.holidays.remove.staff')}</Text>}
        {asks && holidays.isError && !nobody && !holidays.isFetching && (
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
