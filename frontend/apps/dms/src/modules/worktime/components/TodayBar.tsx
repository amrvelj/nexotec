import { Box, Card, Group, Stack, Text } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { fontFamilyMono, purple, radius, slate } from '@nexotec/ui-kit'
import type { WorktimeDayRead } from '../../../api/types'
import { toSwissLocale, type SupportedLanguage } from '../../../i18n'
import { formatHoursMinutes } from '../../../shared/format'
import { minutesOf, wallClock } from '../../../shared/zurichTime'
import { stampTime } from '../myStamp'
import { dayText } from '../dayText'

/** Free room before the first and after the last thing drawn, in minutes. */
const ROOM = 30

/** Today (Z.04): since when, the day as a line — the hours of the pattern, the time present, now — and the sum the server
 * made of it at `readAt`, which is what it says. */
export function TodayBar({ day, readAt }: { day: WorktimeDayRead; readAt: Date }) {
  const { t, i18n } = useTranslation()
  const locale = toSwissLocale(i18n.language as SupportedLanguage)
  const now = wallClock(readAt).time
  const last = day.presences.at(-1)
  const open = day.presences.find((presence) => presence.endedAt === null)
  const state = open
    ? t('worktime.today.since', { time: stampTime(open.startedAt) })
    : last?.endedAt
      ? t('worktime.today.left', { time: stampTime(last.endedAt) })
      : t('worktime.today.notYet')

  const hours = day.hours.map(({ startsAt, endsAt }) => [minutesOf(startsAt), minutesOf(endsAt)] as const)
  const present = day.presences.map(({ startedAt, endedAt }) => [minutesOf(stampTime(startedAt)), minutesOf(endedAt ? stampTime(endedAt) : now)] as const)
  const marks = [...hours, ...present].flat().concat(minutesOf(now))
  const from = Math.max(0, Math.min(...marks) - ROOM)
  const to = Math.min(24 * 60, Math.max(...marks) + ROOM)
  const at = (minute: number) => `${((minute - from) / (to - from)) * 100}%`
  const block = ([start, end]: readonly [number, number], color: string, name: string) => (
    <Box key={`${name}-${start}`} data-today={name} pos="absolute" top={0} bottom={0} left={at(start)} w={`${(Math.max(0, end - start) / (to - from)) * 100}%`} style={{ backgroundColor: color, borderRadius: radius.sm }} />
  )

  return (
    <Card withBorder radius="md" padding="md" component="section" aria-label={t('worktime.today.title')}>
      <Group gap="xl" wrap="nowrap">
        <Stack gap={0} style={{ flexShrink: 0 }}>
          <Text fz="sm" c="dimmed">
            {t('worktime.today.day', { day: dayText(day.day, locale) })}
          </Text>
          <Text fw={700}>{state}</Text>
        </Stack>
        {/* A picture of what the words around it and the table below say. */}
        <Box aria-hidden flex={1} miw={0}>
          <Box pos="relative" h={28} style={{ backgroundColor: slate[1], borderRadius: radius.sm }}>
            {hours.map((span) => block(span, slate[2], 'hours'))}
            {present.map((span) => block(span, purple[2], 'present'))}
            <Box data-today="now" pos="absolute" top={-4} bottom={-4} left={at(minutesOf(now))} w={2} style={{ backgroundColor: purple[6] }} />
          </Box>
          {hours.length > 0 && (
            <Box pos="relative" h={18}>
              <Text fz="xs" c="dimmed" pos="absolute" left={at(hours[0][0])}>
                {day.hours[0].startsAt.slice(0, 5)}
              </Text>
              <Text fz="xs" c="dimmed" pos="absolute" right={`calc(100% - ${at(hours[hours.length - 1][1])})`}>
                {day.hours[hours.length - 1].endsAt.slice(0, 5)}
              </Text>
            </Box>
          )}
        </Box>
        {day.actualMinutes !== null && (
          <Stack gap={0} align="flex-end" style={{ flexShrink: 0 }}>
            <Text fz="sm" c="dimmed">
              {open ? t('worktime.today.untilNow', { time: now }) : t('worktime.today.soFar')}
            </Text>
            <Text fw={700} fz="lg" ff={fontFamilyMono}>
              {formatHoursMinutes(day.actualMinutes)}
            </Text>
          </Stack>
        )}
      </Group>
    </Card>
  )
}
