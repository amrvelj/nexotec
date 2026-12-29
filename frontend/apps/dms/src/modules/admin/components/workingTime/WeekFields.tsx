import { Fragment } from 'react'
import { ActionIcon, Button, Group, Stack, Switch, Table, Text } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { X } from 'lucide-react'
import { TimeField } from '../../../../shared/DateField'
import { proposedDay, WEEKDAYS, withSecondWeek, type DayForm, type DayRef, type WeekNumber, type WeeksForm } from './weekForm'

const HALVES = [
  ['startsAt', 'endsAt'],
  ['secondStartsAt', 'secondEndsAt'],
] as const

/**
 * The hours of a working week (Z.10): a row per weekday with the morning and the afternoon, «arbeitet
 * nicht» and «Zeiten erfassen» on a free day, and the optional second week. Both weeks stand open: a
 * time the field could not read must stay in sight until the form is sent.
 */
export function WeekFields({
  weeks,
  onChange,
  twoWeeks,
  onTwoWeeksChange,
  invalid,
}: {
  weeks: WeeksForm
  onChange: (weeks: WeeksForm) => void
  twoWeeks: boolean
  onTwoWeeksChange: (twoWeeks: boolean) => void
  /** The days whose times cannot be true, once the form was sent with them. */
  invalid: readonly DayRef[]
}) {
  const { t } = useTranslation()
  const setDay = (week: WeekNumber, weekday: number, day: DayForm) => onChange({ ...weeks, [week]: { ...weeks[week], [weekday]: day } })

  return (
    <Stack gap="xs">
      {(twoWeeks ? ([1, 2] as const) : ([1] as const)).map((week) => {
        const title = twoWeeks ? t('workingTime.week.numbered', { week }) : t('workingTime.week.title')
        return (
          <div key={week}>
            <Text fz="sm" fw={600}>
              {title}
            </Text>
            <Table aria-label={title} verticalSpacing={4} horizontalSpacing={6}>
              <Table.Thead>
                <Table.Tr>
                  <Table.Th w={96}>{t('workingTime.week.day')}</Table.Th>
                  <Table.Th>{t('workingTime.week.morning')}</Table.Th>
                  <Table.Th>{t('workingTime.week.afternoon')}</Table.Th>
                  <Table.Th w={36} aria-label={t('workingTime.actions')} />
                </Table.Tr>
              </Table.Thead>
              <Table.Tbody>
                {WEEKDAYS.map((weekday) => {
                  const day = weeks[week][weekday]
                  const name = t(`locations.hours.weekdays.${weekday}`)
                  const refused = invalid.some((ref) => ref.week === week && ref.weekday === weekday)
                  if (!day.works) {
                    return (
                      <Table.Tr key={weekday}>
                        <Table.Td c="dimmed">{name}</Table.Td>
                        <Table.Td colSpan={3}>
                          <Group gap="xs" h={30}>
                            <Text c="dimmed" fz="sm">
                              {t('workingTime.week.off')}
                            </Text>
                            <Button
                              size="compact-sm"
                              variant="subtle"
                              aria-label={t('workingTime.week.enterNamed', { day: name })}
                              onClick={() => setDay(week, weekday, proposedDay(weeks[week], weekday))}
                            >
                              {t('workingTime.week.enter')}
                            </Button>
                          </Group>
                        </Table.Td>
                      </Table.Tr>
                    )
                  }
                  return (
                    <Fragment key={weekday}>
                      <Table.Tr style={refused ? { borderBottom: 'none' } : undefined}>
                        <Table.Td fw={600}>{name}</Table.Td>
                        {HALVES.map((fields) => (
                          <Table.Td key={fields[0]}>
                            <Group gap={4} wrap="nowrap" align="flex-start">
                              {fields.map((field, index) => (
                                <Fragment key={field}>
                                  {index === 1 && <Text lh="30px">–</Text>}
                                  <TimeField
                                    size="xs"
                                    w={86}
                                    aria-label={`${name}: ${t(`workingTime.week.${field}`)}`}
                                    value={day[field]}
                                    onChange={(time) => setDay(week, weekday, { ...day, [field]: time })}
                                    error={refused}
                                  />
                                </Fragment>
                              ))}
                            </Group>
                          </Table.Td>
                        ))}
                        <Table.Td>
                          <ActionIcon
                            variant="subtle"
                            color="gray"
                            aria-label={t('workingTime.week.clearNamed', { day: name })}
                            onClick={() => setDay(week, weekday, { ...day, works: false })}
                          >
                            <X size={16} />
                          </ActionIcon>
                        </Table.Td>
                      </Table.Tr>
                      {refused && (
                        <Table.Tr>
                          <Table.Td colSpan={4} pt={0}>
                            <Text fz="xs" c="red">
                              {t('workingTime.week.invalid', { day: name })}
                            </Text>
                          </Table.Td>
                        </Table.Tr>
                      )}
                    </Fragment>
                  )
                })}
              </Table.Tbody>
            </Table>
          </div>
        )
      })}
      <Switch
        label={t('workingTime.week.second')}
        checked={twoWeeks}
        onChange={(event) => {
          const on = event.currentTarget.checked
          if (on) onChange(withSecondWeek(weeks))
          onTwoWeeksChange(on)
        }}
      />
    </Stack>
  )
}
