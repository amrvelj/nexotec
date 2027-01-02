import type { ReactNode } from 'react'
import { Alert, Button, Card, Group, Skeleton, Stack, Text, Title } from '@mantine/core'
import { useQuery, type UseQueryResult } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { fontFamilyMono } from '@nexotec/ui-kit'
import type { WorktimeDayRead, WorktimePersonDays } from '../../../api/types'
import { toSwissLocale, type SupportedLanguage } from '../../../i18n'
import { apiRefusalText } from '../../../shared/apiRefusal'
import { formatHoursMinutes } from '../../../shared/format'
import { personDaysQuery } from '../dayQueries'
import { dayText } from '../dayText'
import { PhoneBreaks } from './DayBreaks'
import { DayActions, DayNotes, PresenceTimes } from './DayParts'

/** The card of a day read by itself: its title, and waiting, a failed read or the day below it. */
export function PhoneDayCard({ title, read, children }: {
  title: string
  read: UseQueryResult<WorktimePersonDays>
  children: (day: WorktimeDayRead) => ReactNode
}) {
  const { t } = useTranslation()
  const shown = read.data?.items[0]
  return (
    <Card withBorder radius="md" padding="md" component="section" aria-label={title}>
      <Title order={2} size="h5" c="dimmed" tt="uppercase" mb="xs">
        {title}
      </Title>
      {read.isLoading && <Skeleton height={80} />}
      {read.isError && (
        <Alert color="red" role="alert">
          <Stack gap="xs" align="flex-start">
            {apiRefusalText(t, read.error, 'worktime.days.loadError')}
            <Button size="sm" variant="default" onClick={() => void read.refetch()}>
              {t('common.retry')}
            </Button>
          </Stack>
        </Alert>
      )}
      {shown && <Stack gap="sm">{children(shown)}</Stack>}
    </Card>
  )
}

/** What the day came to, its times with everything written by hand, and what the reader may do about them. */
export function PhoneDayTimes({ dealershipId, userId, day, sum }: { dealershipId: string; userId: string; day: WorktimeDayRead; sum: string }) {
  const { t } = useTranslation()
  return (
    <>
      <PresenceTimes presences={day.presences} />
      <DayNotes day={day} />
      {day.actualMinutes !== null && (
        <Group justify="space-between" wrap="nowrap">
          <Text fz="sm" c="dimmed">
            {sum}
          </Text>
          <Text fw={700} ff={fontFamilyMono}>
            {formatHoursMinutes(day.actualMinutes)}
          </Text>
        </Group>
      )}
      <PhoneBreaks dealershipId={dealershipId} userId={userId} day={day} />
      {day.presences.length > 0 && (
        <Text fz="sm" c="dimmed">
          {t('worktime.days.breaksTakenOffActual')} {day.breaks.some((rest) => !rest.taken) && t('worktime.breaks.notTakenCounts')}
        </Text>
      )}
      <DayActions dealershipId={dealershipId} userId={userId} day={day} touch />
    </>
  )
}

/** One day on the phone: where the notification of a correction leads (`?day=`), with the time before and the reason. */
export function PhoneDay({ dealershipId, userId, day }: { dealershipId: string; userId: string; day: string }) {
  const { t, i18n } = useTranslation()
  const read = useQuery(personDaysQuery(dealershipId, userId, day, day))
  return (
    <PhoneDayCard title={dayText(day, toSwissLocale(i18n.language as SupportedLanguage))} read={read}>
      {(shown) => <PhoneDayTimes dealershipId={dealershipId} userId={userId} day={shown} sum={t('worktime.days.columns.actual')} />}
    </PhoneDayCard>
  )
}
