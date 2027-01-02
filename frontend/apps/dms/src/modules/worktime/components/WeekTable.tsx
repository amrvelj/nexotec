import { Fragment, useEffect, useRef } from 'react'
import { ActionIcon, Alert, Button, Card, Group, SegmentedControl, Skeleton, Table, Text } from '@mantine/core'
import { useMediaQuery } from '@mantine/hooks'
import { useQuery } from '@tanstack/react-query'
import { ChevronLeft, ChevronRight } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { fontFamilyMono, purple } from '@nexotec/ui-kit'
import type { WorktimeDayRead } from '../../../api/types'
import { toSwissLocale, type SupportedLanguage } from '../../../i18n'
import { apiRefusalText } from '../../../shared/apiRefusal'
import { calendarWeek, formatHoursMinutes } from '../../../shared/format'
import { shiftDay, zurichToday } from '../../../shared/zurichTime'
import { personDaysQuery } from '../dayQueries'
import { halvesOf, hasNotes, monthText, rangeOf, rangeText, shownDays, type DaysView } from '../days'
import { dayText } from '../dayText'
import { DayBreaks } from './DayBreaks'
import { DayActions, DayNotes, Difference, PresenceTimes } from './DayParts'

/** Below this the sentences of «Notiz» would be a column of single words: they stand below their day instead. */
const NARROW_QUERY = '(max-width: 1439px)'

/** «Woche» | «Monat» (Z.04, FR-Z-04): each day with come, go, what was owed and worked. `opened` is the day a
 * notification leads to: marked, and in sight. */
export function WeekTable({
  dealershipId,
  userId,
  view,
  anchor,
  opened,
  today,
  onView,
  onMove,
}: {
  dealershipId: string
  userId: string
  view: DaysView
  /** A day of the week or month that is shown. */
  anchor: string
  opened: string | null
  /** Today as it was read last, which is more often than the table. */
  today: WorktimeDayRead | undefined
  onView: (view: DaysView) => void
  onMove: (anchor: string) => void
}) {
  const { t, i18n } = useTranslation()
  const locale = toSwissLocale(i18n.language as SupportedLanguage)
  const { from, to } = rangeOf(view, anchor)
  const narrow = useMediaQuery(NARROW_QUERY, false, { getInitialValueInEffect: false })
  const read = useQuery(personDaysQuery(dealershipId, userId, from, to))
  const items = (read.data?.items ?? []).map((item) => (item.day === today?.day ? today : item))
  const days = shownDays(items, opened)
  const total = read.data?.total
  const now = zurichToday()
  const nothingKnown = items.every((day) => day.targetMinutes === null && day.presences.length === 0 && day.absences.length === 0)
  // Somebody else corrects these: the person reads why there is no button.
  const notYours = items.some((day) => day.day < now && day.presences.length > 0 && !day.presences.some((presence) => presence.may.correct))

  const openedRow = useRef<HTMLTableRowElement>(null)
  const loaded = read.data !== undefined
  useEffect(() => {
    if (opened && loaded) openedRow.current?.scrollIntoView?.({ block: 'center' })
  }, [opened, loaded])

  // In the week only the days that are shown name it: «04.01. bis 08.01.2027».
  const heading =
    view === 'month'
      ? monthText(from, locale)
      : t('worktime.days.week', { week: calendarWeek(from), range: rangeText(t, days[0]?.day ?? from, days.at(-1)?.day ?? to, locale) })
  const number = (minutes: number | null) => (minutes === null ? '–' : formatHoursMinutes(minutes))

  return (
    <Card withBorder radius="md" p={0} component="section" aria-label={t('worktime.days.title')}>
      <Group justify="space-between" px="sm" py="sm">
        <Text component="h2" fw={600} fz="lg" m={0} aria-live="polite">
          {heading}
        </Text>
        <Group gap="sm">
          <SegmentedControl
            aria-label={t('worktime.days.title')}
            value={view}
            onChange={(next) => onView(next as DaysView)}
            data={(['week', 'month'] as const).map((value) => ({ value, label: t(`worktime.days.views.${value}`) }))}
          />
          <ActionIcon variant="default" size="lg" aria-label={t(`worktime.days.previous.${view}`)} onClick={() => onMove(shiftDay(from, -1))}>
            <ChevronLeft size={16} />
          </ActionIcon>
          <ActionIcon variant="default" size="lg" aria-label={t(`worktime.days.next.${view}`)} onClick={() => onMove(shiftDay(to, 1))}>
            <ChevronRight size={16} />
          </ActionIcon>
        </Group>
      </Group>
      {read.isLoading && <Skeleton height={260} radius={0} />}
      {read.isError && (
        <Alert color="red" role="alert" radius={0}>
          <Group justify="space-between">
            <Text fz="sm">{apiRefusalText(t, read.error, 'worktime.days.loadError')}</Text>
            <Button size="compact-sm" variant="light" onClick={() => void read.refetch()}>
              {t('common.retry')}
            </Button>
          </Group>
        </Alert>
      )}
      {read.data && nothingKnown && (
        <Text c="dimmed" fz="sm" px="sm" pb="md">
          {t('worktime.days.hoursUnknown')}
        </Text>
      )}
      {read.data && !nothingKnown && (
        <>
          <Table.ScrollContainer minWidth={940}>
            <Table aria-label={heading} verticalSpacing="sm" horizontalSpacing="sm">
              <Table.Thead>
                <Table.Tr>
                  <Table.Th>{t('worktime.days.columns.day')}</Table.Th>
                  <Table.Th>{t('worktime.days.columns.morning')}</Table.Th>
                  <Table.Th>{t('worktime.days.columns.afternoon')}</Table.Th>
                  {/* The column with sentences takes all the others leave. */}
                  <Table.Th w={narrow ? '100%' : undefined}>{t('worktime.days.columns.breaks')}</Table.Th>
                  {!narrow && <Table.Th w="100%">{t('worktime.days.columns.notes')}</Table.Th>}
                  <Table.Th ta="right">{t('worktime.days.columns.target')}</Table.Th>
                  <Table.Th ta="right">{t('worktime.days.columns.actual')}</Table.Th>
                  <Table.Th ta="right">{t('worktime.days.columns.difference')}</Table.Th>
                  <Table.Th aria-label={t('worktime.columns.actions')} />
                </Table.Tr>
              </Table.Thead>
              <Table.Tbody>
                {days.map((day) => {
                  const [morning, afternoon] = halvesOf(day.presences)
                  const isOpened = day.day === opened
                  const below = narrow && hasNotes(day)
                  return (
                    <Fragment key={day.day}>
                      <Table.Tr
                        ref={isOpened ? openedRow : undefined}
                        aria-current={isOpened ? 'date' : undefined}
                        bg={isOpened ? purple[0] : undefined}
                        style={{ verticalAlign: 'top', borderBottom: below ? 'none' : undefined }}
                      >
                        <Table.Td style={{ whiteSpace: 'nowrap' }}>{dayText(day.day, locale, false)}</Table.Td>
                        <Table.Td data-times>
                          <PresenceTimes presences={morning} />
                        </Table.Td>
                        <Table.Td data-times>
                          <PresenceTimes presences={afternoon} />
                        </Table.Td>
                        <Table.Td data-breaks>
                          <DayBreaks dealershipId={dealershipId} userId={userId} day={day} />
                        </Table.Td>
                        {!narrow && (
                          <Table.Td data-notes>
                            <DayNotes day={day} />
                          </Table.Td>
                        )}
                        <Table.Td ta="right" ff={fontFamilyMono}>
                          {number(day.targetMinutes)}
                        </Table.Td>
                        <Table.Td ta="right" ff={fontFamilyMono}>
                          {number(day.actualMinutes)}
                        </Table.Td>
                        <Table.Td ta="right" style={{ whiteSpace: 'nowrap' }}>
                          {/* Today still runs: until it is over it would only read as a minus. */}
                          {day.differenceMinutes !== null && day.day < now && <Difference minutes={day.differenceMinutes} />}
                        </Table.Td>
                        <Table.Td ta="right" style={{ whiteSpace: 'nowrap' }}>
                          <DayActions dealershipId={dealershipId} userId={userId} day={day} />
                        </Table.Td>
                      </Table.Tr>
                      {below && (
                        <Table.Tr bg={isOpened ? purple[0] : undefined}>
                          <Table.Td />
                          <Table.Td data-notes colSpan={7} pt={0}>
                            <DayNotes day={day} />
                          </Table.Td>
                        </Table.Tr>
                      )}
                    </Fragment>
                  )
                })}
              </Table.Tbody>
              {total?.throughDay && (
                <Table.Tfoot>
                  <Table.Tr>
                    <Table.Th colSpan={narrow ? 4 : 5} scope="row">
                      {t(`worktime.days.views.${view}`)}{' '}
                      {total.throughDay < to && now <= to && (
                        <Text component="span" fz="sm" c="dimmed" ml="xs">
                          {t('worktime.days.through', { day: dayText(total.throughDay, locale, false) })}
                        </Text>
                      )}
                    </Table.Th>
                    <Table.Td ta="right" ff={fontFamilyMono} fw={700}>
                      {number(total.targetMinutes)}
                    </Table.Td>
                    <Table.Td ta="right" ff={fontFamilyMono} fw={700}>
                      {number(total.actualMinutes)}
                    </Table.Td>
                    <Table.Td ta="right" style={{ whiteSpace: 'nowrap' }}>
                      <Difference minutes={total.differenceMinutes} bold />
                    </Table.Td>
                    <Table.Td />
                  </Table.Tr>
                </Table.Tfoot>
              )}
            </Table>
          </Table.ScrollContainer>
          <Text c="dimmed" fz="sm" px="sm" py="sm">
            {t('worktime.days.breaksTakenOff')} {days.some((day) => day.breaks.some((rest) => !rest.taken)) && `${t('worktime.breaks.notTakenCounts')} `}
            {notYours && t('apiRefusal.reasons.worktime_correction_not_yours')}
          </Text>
        </>
      )}
    </Card>
  )
}
