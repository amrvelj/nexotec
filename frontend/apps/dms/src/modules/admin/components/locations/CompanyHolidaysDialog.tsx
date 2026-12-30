import { useState } from 'react'
import { Alert, Anchor, Button, Checkbox, Group, Select, Skeleton, Stack, Table, Text } from '@mantine/core'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { FormDialog } from '@nexotec/ui-kit'
import { api } from '../../../../api/client'
import type { ClosureRead, WorktimeClosureHolidays, WorktimeClosureHolidaysWrite, WorktimeClosurePerson } from '../../../../api/types'
import { toSwissLocale, type SupportedLanguage } from '../../../../i18n'
import { apiRefusalText } from '../../../../shared/apiRefusal'
import { entryName } from '../../../../shared/displayNames'
import { formatNumber } from '../../../../shared/format'
import { RefusalAlert } from '../../../../shared/RefusalAlert'
import { useIdempotencyKey } from '../../../../shared/useIdempotencyKey'
import { useSave } from '../../../../shared/useSave'
import { workingTimeKey } from '../workingTime/workingTimeQueries'
import { closureDays, closureHolidaysPath, closureHolidaysQuery } from './closures'

const CAN_BE_ENTERED: WorktimeClosurePerson['state'][] = ['not_entered', 'differs', 'no_pattern']

/** «Ferien für alle Personen dieses Standorts eintragen» (FR-Z-27): who gets how many days, each person
 * to be taken out. The closure is saved already and stands without this step. */
export function CompanyHolidaysDialog({
  dealershipId,
  closure,
  moved,
  onClose,
}: {
  dealershipId: string
  closure: ClosureRead
  /** The closure's days were just changed: the holidays entered before are to follow them. */
  moved: boolean
  onClose: () => void
}) {
  const { t, i18n } = useTranslation()
  const queryClient = useQueryClient()
  const idempotency = useIdempotencyKey()
  const query = closureHolidaysQuery(dealershipId, closure.id)
  const holidays = useQuery(query)
  // Only what was changed by hand; the proposal follows the server's answer.
  const [picked, setPicked] = useState<Readonly<Record<string, boolean>>>({})
  const [categoryId, setCategoryId] = useState<string | null>(null)
  const [problem, setProblem] = useState<string | null>(null)
  const { refusal, reloadLabel, submitting, submit } = useSave('locations.holidays.people.saveError')

  const people = holidays.data?.people ?? []
  const open = people.filter((person) => CAN_BE_ENTERED.includes(person.state))
  // Not proposed: whose hours nobody knows, whom it costs no day, and whose own days were set apart from the closure's.
  const proposed = (person: WorktimeClosurePerson) =>
    person.state === 'differs' ? moved : person.state === 'not_entered' && Number(person.days) > 0
  const isTicked = (person: WorktimeClosurePerson) => picked[person.userId] ?? proposed(person)
  const ticked = open.filter(isTicked)
  const chosen = categoryId ?? holidays.data?.categoryId ?? null
  const categories = holidays.data?.categories ?? []
  const period = closureDays(closure, t, toSwissLocale(i18n.language as SupportedLanguage))

  const reload = () => {
    setPicked({})
    setProblem(null)
    void holidays.refetch()
  }
  const send = async (body: WorktimeClosureHolidaysWrite) => {
    const answer = await api.post<WorktimeClosureHolidays>(closureHolidaysPath(dealershipId, closure.id), body, idempotency.headers(body))
    idempotency.renew()
    queryClient.setQueryData(query.queryKey, answer)
    void queryClient.invalidateQueries({ queryKey: workingTimeKey(dealershipId) })
    // Somebody was away by then: the server leaves them as they are, and the list says so.
    const left = answer.people.filter((person) => body.userIds.includes(person.userId) && person.state !== 'entered')
    if (left.length === 0) return onClose()
    setPicked({})
    setProblem(t('locations.holidays.people.notEntered', { names: left.map((person) => person.userLabel).join(', ') }))
  }

  return (
    <FormDialog
      opened
      size="lg"
      onClose={onClose}
      title={t('locations.holidays.people.title')}
      submitLabel={t('locations.holidays.people.submit')}
      cancelLabel={t('locations.holidays.people.later')}
      submitting={submitting}
      onSubmit={() => {
        if (!holidays.data) return
        if (chosen === null) return setProblem(t('locations.holidays.people.noCategory'))
        if (ticked.length === 0) return setProblem(t('locations.holidays.people.choose'))
        setProblem(null)
        return submit(() => send({ categoryId: chosen, userIds: ticked.map((person) => person.userId) }))
      }}
    >
      <Stack gap="sm">
        <RefusalAlert refusal={refusal} reloadLabel={reloadLabel} onReload={reload} />
        {problem && (
          <Alert color="red" role="alert">
            {problem}
          </Alert>
        )}
        {holidays.isError && (
          <Alert color="red" role="alert">
            <Group justify="space-between" wrap="nowrap">
              <Text fz="sm">{apiRefusalText(t, holidays.error, 'locations.holidays.people.loadError')}</Text>
              <Button size="compact-xs" variant="light" onClick={reload}>
                {t('common.retry')}
              </Button>
            </Group>
          </Alert>
        )}
        {holidays.isPending && <Skeleton height={160} radius="md" />}
        {holidays.data && (
          <>
            <Text fz="sm">{t('locations.holidays.people.intro', { name: closure.reason, period })}</Text>
            {categories.length > 1 && (
              <Select
                label={t('locations.holidays.people.category')}
                data={categories.map((category) => ({ value: category.id, label: entryName(category, i18n.language) }))}
                value={chosen}
                onChange={setCategoryId}
                allowDeselect={false}
              />
            )}
            {people.length === 0 ? (
              <Text c="dimmed" fz="sm">
                {t('locations.holidays.people.nobody')}
              </Text>
            ) : (
              <Table aria-label={t('locations.holidays.people.title')} verticalSpacing="xs">
                <Table.Thead>
                  <Table.Tr>
                    <Table.Th w={40}>
                      {open.length > 0 && (
                        <Checkbox
                          aria-label={t('locations.holidays.people.all')}
                          checked={ticked.length === open.length}
                          indeterminate={ticked.length > 0 && ticked.length < open.length}
                          onChange={(event) => {
                            const all = event.currentTarget.checked
                            setPicked(Object.fromEntries(open.map((person) => [person.userId, all])))
                          }}
                        />
                      )}
                    </Table.Th>
                    <Table.Th>{t('locations.holidays.people.person')}</Table.Th>
                    <Table.Th ta="right">{t('locations.holidays.people.days')}</Table.Th>
                    <Table.Th>{t('locations.holidays.people.state')}</Table.Th>
                  </Table.Tr>
                </Table.Thead>
                <Table.Tbody>
                  {people.map((person) => {
                    const state = t(`locations.holidays.people.states.${person.state}`)
                    return (
                      <Table.Tr key={person.userId}>
                        <Table.Td>
                          {open.includes(person) && (
                            <Checkbox
                              aria-label={person.userLabel}
                              checked={isTicked(person)}
                              onChange={(event) => {
                                const checked = event.currentTarget.checked
                                setPicked((current) => ({ ...current, [person.userId]: checked }))
                              }}
                            />
                          )}
                        </Table.Td>
                        <Table.Td>{person.userLabel}</Table.Td>
                        <Table.Td ta="right">
                          {person.days === null ? t('locations.holidays.people.daysUnknown') : formatNumber(Number(person.days))}
                        </Table.Td>
                        <Table.Td>
                          {person.absenceId ? (
                            <Anchor
                              component={Link}
                              to={`/time?absence=${person.absenceId}`}
                              fz="sm"
                              aria-label={`${state}. ${t('locations.holidays.people.openAbsence', { name: person.userLabel })}`}
                            >
                              {state}
                            </Anchor>
                          ) : (
                            <Text c="dimmed" fz="sm">
                              {state}
                            </Text>
                          )}
                        </Table.Td>
                      </Table.Tr>
                    )
                  })}
                </Table.Tbody>
              </Table>
            )}
          </>
        )}
      </Stack>
    </FormDialog>
  )
}
