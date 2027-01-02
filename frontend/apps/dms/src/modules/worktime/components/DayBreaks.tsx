import { Box, Group, Menu, Stack, Text } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { Badge, BusyButton } from '@nexotec/ui-kit'
import type { WorktimeDayBreak, WorktimeDayRead } from '../../../api/types'
import { toSwissLocale, type SupportedLanguage } from '../../../i18n'
import { formatHoursMinutes } from '../../../shared/format'
import { RefusalAlert } from '../../../shared/RefusalAlert'
import { minutesOf } from '../../../shared/zurichTime'
import { breaksInDay, withPaid } from '../days'
import { dayText } from '../dayText'
import { useBreakMark, type BreakMarking } from '../useBreakMark'

interface OfPerson {
  dealershipId: string
  userId: string
  day: WorktimeDayRead
}

/** A badge is one line: a longer name stands beside it. */
const NAME_IN_BADGE = 16

/** «Nicht gemacht», or «Doch gemacht» where somebody said so; nothing for who may say neither. */
function MarkButton({ rest, day, marking, touch = false }: { rest: WorktimeDayBreak; day: string; marking: BreakMarking; touch?: boolean }) {
  const { t, i18n } = useTranslation()
  if (!rest.may.mark) return null
  const text = t(rest.taken ? 'worktime.breaks.markNotTaken' : 'worktime.breaks.markTaken')
  return (
    <BusyButton
      busy={marking.sending === rest.breakId}
      variant="subtle"
      {...(touch ? { h: 44, px: 'xs' } : { size: 'compact-sm', px: 4 })}
      style={{ flexShrink: 0 }}
      aria-label={`${text}: ${rest.name}, ${dayText(day, toSwissLocale(i18n.language as SupportedLanguage))}`}
      onClick={() => void marking.mark(rest.breakId, !rest.taken)}
    >
      {text}
    </BusyButton>
  )
}

/** The day's line of the column «Pausen» (Z.04): «Znüni 0:20», or «Znüni nicht gemacht» with the way back. */
export function DayBreaks({ dealershipId, userId, day }: OfPerson) {
  const { t } = useTranslation()
  const marking = useBreakMark({ dealershipId, userId, day: day.day })
  const shown = breaksInDay(day)
  if (shown.length === 0) return null
  return (
    <Stack gap={4}>
      {shown.map((rest) => (
        <Group key={rest.breakId} gap={4}>
          {rest.taken ? (
            <Text fz="sm" style={{ overflowWrap: 'anywhere' }}>
              {withPaid(t, rest, `${rest.name} ${formatHoursMinutes(rest.minutes)}`)}
            </Text>
          ) : rest.name.length <= NAME_IN_BADGE ? (
            <Badge tone="warning">{t('worktime.breaks.notTaken', { name: rest.name })}</Badge>
          ) : (
            <>
              <Text fz="sm" style={{ overflowWrap: 'anywhere' }}>
                {rest.name}
              </Text>
              <Badge tone="warning">{t('worktime.breaks.markNotTaken')}</Badge>
            </>
          )}
          <MarkButton rest={rest} day={day.day} marking={marking} />
        </Group>
      ))}
      <RefusalAlert refusal={marking.refusal} reloadLabel={marking.reloadLabel} onReload={marking.reload} onClose={marking.clear} />
    </Stack>
  )
}

/** The breaks of a day on the phone (Z.13): «Znüni 09:00 bis 09:20», and the button of a thumb's size. */
export function PhoneBreaks({ dealershipId, userId, day }: OfPerson) {
  const { t } = useTranslation()
  const marking = useBreakMark({ dealershipId, userId, day: day.day })
  const shown = breaksInDay(day)
  if (shown.length === 0) return null
  return (
    <Stack gap={4} data-breaks>
      {shown.map((rest) => {
        const span = t('worktime.breaks.span', { name: rest.name, from: rest.startsAt.slice(0, 5), to: rest.endsAt.slice(0, 5) })
        const partly = rest.taken && rest.minutes < minutesOf(rest.endsAt) - minutesOf(rest.startsAt)
        return (
          <Group key={rest.breakId} justify="space-between" wrap="nowrap" gap="xs">
            <Box miw={0}>
              <Text fz="sm" c="dimmed" style={{ overflowWrap: 'anywhere' }}>
                {withPaid(t, rest, span)}
                {partly && `, ${t('worktime.breaks.part', { minutes: formatHoursMinutes(rest.minutes) })}`}
              </Text>
              {!rest.taken && <Badge tone="warning">{t('worktime.breaks.markNotTaken')}</Badge>}
            </Box>
            <MarkButton rest={rest} day={day.day} marking={marking} touch />
          </Group>
        )
      })}
      <RefusalAlert refusal={marking.refusal} reloadLabel={marking.reloadLabel} onReload={marking.reload} onClose={marking.clear} />
    </Stack>
  )
}

/** «Pause nicht gemacht» beside today's line (Z.04): one tap for the only break so far, a choice where there were
 * several. Taking it back is in the table, so a second press of this button never undoes the first. */
export function NotTakenButton({ day, marking }: { day: WorktimeDayRead; marking: BreakMarking }) {
  const { t } = useTranslation()
  const open = day.breaks.filter((rest) => rest.taken && rest.may.mark)
  const button = (onClick?: () => void) => (
    <BusyButton variant="default" style={{ flexShrink: 0 }} busy={marking.sending !== null} onClick={onClick}>
      {t('worktime.breaks.todayNotTaken')}
    </BusyButton>
  )
  if (open.length === 0) return null
  if (open.length === 1) return button(() => void marking.mark(open[0].breakId, false))
  return (
    <Menu position="bottom-end" shadow="md" withinPortal>
      <Menu.Target>{button()}</Menu.Target>
      <Menu.Dropdown>
        {open.map((rest) => (
          <Menu.Item key={rest.breakId} onClick={() => void marking.mark(rest.breakId, false)}>
            {t('worktime.breaks.span', { name: rest.name, from: rest.startsAt.slice(0, 5), to: rest.endsAt.slice(0, 5) })}
          </Menu.Item>
        ))}
      </Menu.Dropdown>
    </Menu>
  )
}
