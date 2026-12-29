import { useState } from 'react'
import { Alert, Anchor, Button, Card, Group, Skeleton, Table, Text } from '@mantine/core'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { formatNumber } from '@nexotec/ui-kit'
import { api } from '../../../api/client'
import type { WorktimeAbsenceRead } from '../../../api/types'
import { toSwissLocale, type SupportedLanguage } from '../../../i18n'
import { apiRefusalText } from '../../../shared/apiRefusal'
import { closeOnly } from '../../../shared/closeOnly'
import { ConfirmDialog } from '../../../shared/ConfirmDialog'
import { formatDate } from '../../../shared/format'
import { absencePath, personAbsencesQuery, worktimeKey } from '../absenceQueries'
import { periodText } from '../period'
import { AbsenceLabel } from './AbsenceLabel'
import { AbsenceStateBadge } from './AbsenceStateBadge'

/** «Meine Absenzen» (Z.04, FR-Z-04): the person's own, the latest first, whatever became of them. The
 * days are the link to the absence; a request is taken back from the row. */
export function MyAbsences({ dealershipId, userId }: { dealershipId: string; userId: string }) {
  const { t, i18n } = useTranslation()
  const locale = toSwissLocale(i18n.language as SupportedLanguage)
  const queryClient = useQueryClient()
  const list = useQuery(personAbsencesQuery(dealershipId, userId))
  const [withdrawing, setWithdrawing] = useState<WorktimeAbsenceRead | null>(null)
  const refresh = () => queryClient.invalidateQueries({ queryKey: worktimeKey(dealershipId) })
  const items = list.data?.items ?? []
  const title = t('worktime.mine.title')

  return (
    <Card withBorder radius="md" p={0} component="section" aria-label={title}>
      <Text component="h2" fw={600} fz="lg" m={0} px="md" py="sm">
        {title}
      </Text>
      {list.isLoading && <Skeleton height={160} radius={0} />}
      {list.isError && (
        <Alert color="red" role="alert" radius={0}>
          <Group justify="space-between">
            <Text fz="sm">{apiRefusalText(t, list.error, 'worktime.loadError')}</Text>
            <Button size="compact-sm" variant="light" onClick={() => void list.refetch()}>
              {t('common.retry')}
            </Button>
          </Group>
        </Alert>
      )}
      {list.data && items.length === 0 && (
        <Text c="dimmed" fz="sm" px="md" pb="md">
          {t('worktime.mine.empty')}
        </Text>
      )}
      {items.length > 0 && (
        <Table.ScrollContainer minWidth={620}>
          <Table aria-label={title} verticalSpacing="sm" horizontalSpacing="md">
            <Table.Thead>
              <Table.Tr>
                <Table.Th>{t('worktime.columns.category')}</Table.Th>
                <Table.Th>{t('worktime.columns.when')}</Table.Th>
                <Table.Th>{t('worktime.columns.days')}</Table.Th>
                <Table.Th>{t('worktime.columns.state')}</Table.Th>
                <Table.Th aria-label={t('worktime.columns.actions')} />
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {items.map((absence) => {
                const when = periodText(t, absence, locale)
                return (
                  <Table.Tr key={absence.id}>
                    <Table.Td maw={240}>
                      <AbsenceLabel label={absence.category} approved={absence.state === 'approved'} />
                    </Table.Td>
                    <Table.Td style={{ overflowWrap: 'anywhere' }}>
                      <Anchor component={Link} to={`?absence=${absence.id}`} fz="sm">
                        {when}
                      </Anchor>
                      {absence.note && (
                        <Text fz="sm" c="dimmed">
                          {absence.note}
                        </Text>
                      )}
                    </Table.Td>
                    <Table.Td>{absence.days === null ? t('worktime.daysUnknown') : formatNumber(Number(absence.days))}</Table.Td>
                    <Table.Td>
                      <Group gap="xs">
                        <AbsenceStateBadge absence={absence} />
                        {absence.decidedByName && absence.decidedAt && (
                          <Text fz="sm" c="dimmed">
                            {absence.decidedByName}, {formatDate(absence.decidedAt, locale)}
                          </Text>
                        )}
                      </Group>
                    </Table.Td>
                    <Table.Td ta="right">
                      {absence.state === 'requested' && absence.may.withdraw && (
                        <Button
                          variant="subtle"
                          size="compact-sm"
                          aria-label={t('worktime.mine.withdrawNamed', { period: when })}
                          onClick={() => setWithdrawing(absence)}
                        >
                          {t('worktime.mine.withdraw')}
                        </Button>
                      )}
                    </Table.Td>
                  </Table.Tr>
                )
              })}
            </Table.Tbody>
          </Table>
        </Table.ScrollContainer>
      )}
      {withdrawing && (
        <ConfirmDialog
          title={t('worktime.confirm.withdraw.title')}
          body={t('worktime.confirm.withdraw.body', { period: periodText(t, withdrawing, locale) })}
          actionLabel={t('worktime.act.withdraw')}
          fallbackKey="worktime.saveError"
          onClose={() => setWithdrawing(closeOnly(withdrawing))}
          onReload={() => {
            setWithdrawing(null)
            void refresh()
          }}
          onConfirm={async () => {
            await api.post(`${absencePath(dealershipId, withdrawing.id)}/withdrawal`, undefined, { 'If-Match': String(withdrawing.version) })
            setWithdrawing(closeOnly(withdrawing))
            await refresh()
          }}
        />
      )}
    </Card>
  )
}
