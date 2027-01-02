import { Alert, Button, Card, Group, Skeleton, Stack, Text, Title } from '@mantine/core'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { fontFamilyMono } from '@nexotec/ui-kit'
import { toSwissLocale, type SupportedLanguage } from '../../../i18n'
import { apiRefusalText } from '../../../shared/apiRefusal'
import { formatHoursMinutes } from '../../../shared/format'
import { personDaysQuery } from '../dayQueries'
import { dayText } from '../period'
import { DayActions, DayNotes, PresenceTimes } from './DayParts'

/** One day on the phone: where the notification of a correction leads (`?day=`), with the time before and the reason. */
export function PhoneDay({ dealershipId, userId, day }: { dealershipId: string; userId: string; day: string }) {
  const { t, i18n } = useTranslation()
  const title = dayText(day, toSwissLocale(i18n.language as SupportedLanguage))
  const read = useQuery(personDaysQuery(dealershipId, userId, day, day))
  const shown = read.data?.items[0]
  return (
    <Card withBorder radius="md" padding="md" component="section" aria-label={title}>
      <Title order={2} size="h5" mb="xs">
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
      {shown && (
        <Stack gap="sm">
          <PresenceTimes presences={shown.presences} />
          <DayNotes day={shown} />
          {shown.actualMinutes !== null && (
            <Group justify="space-between">
              <Text fz="sm" c="dimmed">
                {t('worktime.days.columns.actual')}
              </Text>
              <Text fw={700} ff={fontFamilyMono}>
                {formatHoursMinutes(shown.actualMinutes)}
              </Text>
            </Group>
          )}
          {shown.presences.length > 0 && (
            <Text fz="sm" c="dimmed">
              {t('worktime.days.breaksTakenOffActual')}
            </Text>
          )}
          <DayActions dealershipId={dealershipId} userId={userId} day={shown} />
        </Stack>
      )}
    </Card>
  )
}
