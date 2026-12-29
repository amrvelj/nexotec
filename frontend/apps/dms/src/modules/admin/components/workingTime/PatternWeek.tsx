import { Stack, Table, Text } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { typography } from '@nexotec/ui-kit'
import type { WorktimePatternRead } from '../../../../api/types'
import { formatHoursMinutes } from '../../../../shared/format'
import { hhmm, WEEKDAYS, weekOn } from './weekForm'

const mono = { fontFamily: typography.mono.family }

/**
 * A pattern as it holds (Z.10), read only: each day's hours and the target the server works out of
 * them less the unpaid breaks, and the week against the full week. In a two-week rhythm both weeks,
 * the running one marked, and the average, which is what the percent is measured by.
 */
export function PatternWeek({ pattern, fullWeekMinutes, today }: { pattern: WorktimePatternRead; fullWeekMinutes: number | null; today: string }) {
  const { t } = useTranslation()
  const target =
    pattern.breaksTakenOff.length > 0
      ? t('workingTime.person.targetWithout', { breaks: pattern.breaksTakenOff.join(', ') })
      : t('workingTime.person.target')
  const kind = pattern.twoWeeks ? 'average' : 'total'
  const total =
    pattern.percent !== null && fullWeekMinutes !== null
      ? t(`workingTime.person.${kind}Of`, {
          percent: t('workingTime.person.percent', { value: pattern.percent }),
          full: formatHoursMinutes(fullWeekMinutes),
        })
      : t(`workingTime.person.${kind}`)
  const running = weekOn(pattern.weekOneStartsOn, today)
  const totalRow = (label: string, minutes: number) => (
    <Table.Tr>
      <Table.Td colSpan={3} fw={700}>
        {label}
      </Table.Td>
      <Table.Td ta="right" fw={700} style={mono}>
        {formatHoursMinutes(minutes)}
      </Table.Td>
    </Table.Tr>
  )

  return (
    <Stack gap="md">
      {(pattern.twoWeeks ? [1, 2] : [1]).map((week) => {
        const days = pattern.days.filter((day) => (day.week ?? 1) === week)
        const title = pattern.twoWeeks ? t('workingTime.week.numbered', { week }) : t('workingTime.week.title')
        return (
          <div key={week}>
            {pattern.twoWeeks && (
              <Text fz="sm" fw={600}>
                {title}
                {week === running && (
                  <Text span fz="sm" c="dimmed">
                    {' '}
                    · {t('workingTime.person.thisWeek')}
                  </Text>
                )}
              </Text>
            )}
            <Table.ScrollContainer minWidth={440}>
              <Table aria-label={title}>
                <Table.Thead>
                  <Table.Tr>
                    <Table.Th w={64}>{t('workingTime.week.day')}</Table.Th>
                    <Table.Th>{t('workingTime.week.morning')}</Table.Th>
                    <Table.Th>{t('workingTime.week.afternoon')}</Table.Th>
                    <Table.Th ta="right">{target}</Table.Th>
                  </Table.Tr>
                </Table.Thead>
                <Table.Tbody>
                  {/* Sunday only for who works on it. */}
                  {WEEKDAYS.filter((weekday) => weekday !== 7 || pattern.days.some((day) => day.weekday === 7)).map((weekday) => {
                    const day = days.find((entry) => entry.weekday === weekday)
                    return (
                      <Table.Tr key={weekday} c={day ? undefined : 'dimmed'}>
                        <Table.Td fw={600}>{t(`workingTime.weekdaysShort.${weekday}`)}</Table.Td>
                        {day ? (
                          <>
                            <Table.Td>{`${hhmm(day.startsAt)} – ${hhmm(day.endsAt)}`}</Table.Td>
                            <Table.Td>{day.secondStartsAt ? `${hhmm(day.secondStartsAt)} – ${hhmm(day.secondEndsAt)}` : ''}</Table.Td>
                          </>
                        ) : (
                          <Table.Td colSpan={2}>{t('workingTime.week.off')}</Table.Td>
                        )}
                        <Table.Td ta="right" style={mono}>
                          {formatHoursMinutes(day?.targetMinutes ?? 0)}
                        </Table.Td>
                      </Table.Tr>
                    )
                  })}
                  {pattern.twoWeeks
                    ? totalRow(t('workingTime.person.weekTotal'), days.reduce((sum, day) => sum + day.targetMinutes, 0))
                    : totalRow(total, pattern.weekMinutes)}
                </Table.Tbody>
              </Table>
            </Table.ScrollContainer>
          </div>
        )
      })}
      {pattern.twoWeeks && (
        <Text fz="sm" fw={700} px="xs" style={{ display: 'flex', justifyContent: 'space-between' }}>
          <span>{total}</span>
          <span style={mono}>{formatHoursMinutes(pattern.weekMinutes)}</span>
        </Text>
      )}
    </Stack>
  )
}
