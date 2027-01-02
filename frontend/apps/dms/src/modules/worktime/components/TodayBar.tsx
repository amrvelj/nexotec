import { Box, Card, Group, Stack, Text } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { fontFamilyMono, purple, radius, slate, white } from '@nexotec/ui-kit'
import type { WorktimeDayRead } from '../../../api/types'
import { toSwissLocale, type SupportedLanguage } from '../../../i18n'
import { formatHoursMinutes } from '../../../shared/format'
import { minutesOf, wallClock } from '../../../shared/zurichTime'
import { stampTime } from '../myStamp'
import { dayText } from '../dayText'
import { RefusalAlert } from '../../../shared/RefusalAlert'
import { useBreakMark } from '../useBreakMark'
import { NotTakenButton } from './DayBreaks'

/** Free room before the first and after the last thing drawn, in minutes. */
const ROOM = 30

/** What the first and the last time below the line take: no break's name is written there. */
const TIME_WIDTH = 42

const HATCHED = `repeating-linear-gradient(135deg, ${slate[4]} 0 4px, ${white} 4px 8px)`

/** Today (Z.04): since when, the day as a line — the hours of the pattern, the time present, the breaks, now — and the sum the
 * server made of it at `readAt`, which is what it says. A break is grey, and hatched as far as it was taken while
 * the person was present; one «nicht gemacht» is time present like any other. */
export function TodayBar({ dealershipId, userId, day, readAt }: { dealershipId: string; userId: string; day: WorktimeDayRead; readAt: Date }) {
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

  const marking = useBreakMark({ dealershipId, userId, day: day.day })

  const hours = day.hours.map(({ startsAt, endsAt }) => [minutesOf(startsAt), minutesOf(endsAt)] as const)
  const present = day.presences.map(({ startedAt, endedAt }) => [minutesOf(stampTime(startedAt)), minutesOf(endedAt ? stampTime(endedAt) : now)] as const)
  const marks = [...hours, ...present].flat().concat(minutesOf(now))
  const from = Math.max(0, Math.min(...marks) - ROOM)
  const to = Math.min(24 * 60, Math.max(...marks) + ROOM)
  const at = (minute: number) => `${((minute - from) / (to - from)) * 100}%`
  const breaks = day.breaks
    .map(({ breakId, name, taken, startsAt, endsAt }) => ({ breakId, name, taken, start: minutesOf(startsAt), end: minutesOf(endsAt) }))
    // A break of the night shift would only make everybody else's day small.
    .filter(({ start, end }) => start >= from && end <= to)
    .sort((one, other) => one.start - other.start)
  const taken = breaks.filter((rest) => rest.taken).flatMap(({ start, end }) =>
    present.map(([came, left]) => [Math.max(start, came), Math.min(end, left)] as const).filter(([begins, ends]) => begins < ends),
  )
  const opens = hours[0]?.[0]
  const closes = hours.at(-1)?.[1]
  const block = ([start, end]: readonly [number, number], background: string, name: string) => (
    <Box key={`${name}-${start}`} data-today={name} pos="absolute" top={0} bottom={0} left={at(start)} w={`${(Math.max(0, end - start) / (to - from)) * 100}%`} style={{ background, borderRadius: radius.sm }} />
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
            {breaks.map(({ start, end }) => block([start, end], slate[3], 'break'))}
            {present.map((span) => block(span, purple[2], 'present'))}
            {taken.map((span) => block(span, HATCHED, 'taken'))}
            <Box data-today="now" pos="absolute" top={-4} bottom={-4} left={at(minutesOf(now))} w={2} style={{ backgroundColor: purple[6] }} />
          </Box>
          {(hours.length > 0 || breaks.length > 0) && (
            <Box pos="relative" h={18}>
              {opens !== undefined && closes !== undefined && (
                <>
                  <Text fz="xs" c="dimmed" pos="absolute" left={at(opens)}>
                    {day.hours[0].startsAt.slice(0, 5)}
                  </Text>
                  <Text fz="xs" c="dimmed" pos="absolute" right={`calc(100% - ${at(closes)})`}>
                    {day.hours[day.hours.length - 1].endsAt.slice(0, 5)}
                  </Text>
                </>
              )}
              {/* Each name has the room up to the next one. */}
              {breaks.map(({ breakId, name, start }, index) => (
                <Text
                  key={breakId}
                  data-today="name"
                  fz="xs"
                  c="dimmed"
                  pos="absolute"
                  truncate
                  pr={4}
                  left={opens !== undefined && start >= opens ? `max(${at(start)}, calc(${at(opens)} + ${TIME_WIDTH}px))` : at(start)}
                  right={`max(calc(100% - ${at(breaks[index + 1]?.start ?? to)}), ${closes !== undefined && start < closes ? `calc(100% - ${at(closes)} + ${TIME_WIDTH}px)` : '0px'})`}
                >
                  {name}
                </Text>
              ))}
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
        <NotTakenButton day={day} marking={marking} />
      </Group>
      {marking.refusal && (
        <Box mt="sm">
          <RefusalAlert refusal={marking.refusal} reloadLabel={marking.reloadLabel} onReload={marking.reload} onClose={marking.clear} />
        </Box>
      )}
    </Card>
  )
}
