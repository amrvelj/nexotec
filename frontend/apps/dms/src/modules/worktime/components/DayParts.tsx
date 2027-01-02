import { useState } from 'react'
import { Box, Button, Flex, Group, Stack, Text } from '@mantine/core'
import { useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Badge, fontFamilyMono, semantic } from '@nexotec/ui-kit'
import type { WorktimeDayRead, WorktimePresenceRead } from '../../../api/types'
import { toSwissLocale, type SupportedLanguage } from '../../../i18n'
import { closeOnly } from '../../../shared/closeOnly'
import { entryName } from '../../../shared/displayNames'
import { worktimeKey } from '../absenceQueries'
import { formatHoursMinutes } from '../../../shared/format'
import { breakMarkText, correctionText, hasNotes, signedHoursMinutes, timesText } from '../days'
import { dayText } from '../dayText'
import { AbsenceLabel } from './AbsenceLabel'
import { AddPresenceDialog } from './AddPresenceDialog'
import { CorrectionDialog } from './CorrectionDialog'
import { MissingEndDialog } from './MissingEndDialog'
import { ReasonField } from './ReasonField'

const useLocale = () => toSwissLocale(useTranslation().i18n.language as SupportedLanguage)

/** In one piece; only the weekday of an end past midnight, «(Di)», may stand below. */
function Times({ text }: { text: string }) {
  const weekday = text.indexOf(' (')
  const end = weekday < 0 ? text.length : weekday
  return (
    <>
      <span style={{ whiteSpace: 'nowrap' }}>{text.slice(0, end)}</span>
      {text.slice(end)}
    </>
  )
}

/** The times of some presences, one below the other; one without its end says so. */
export function PresenceTimes({ presences }: { presences: WorktimePresenceRead[] }) {
  const { t } = useTranslation()
  const locale = useLocale()
  return (
    <Stack gap={4}>
      {presences.map((presence) => (
        <Group key={presence.id} gap="xs">
          <Text
            component="span"
            fz="sm"
            ff={fontFamilyMono}
            title={t(presence.endSource ? 'worktime.days.stampedFromTo' : 'worktime.days.stampedFrom', {
              start: t(`worktime.days.source.${presence.startSource}`),
              end: presence.endSource && t(`worktime.days.source.${presence.endSource}`),
            })}
          >
            <Times text={timesText(t, presence.startedAt, presence.endedAt, locale)} />
          </Text>
          {presence.endMissing && <Badge tone="warning">{t('shell.stamp.missing.title')}</Badge>}
        </Group>
      ))}
    </Stack>
  )
}

/** What else there is to a day: free days, approved absences, a break shorter than the law's, and everything that was
 * written by hand, a time with the one before it. */
export function DayNotes({ day }: { day: WorktimeDayRead }) {
  const { t, i18n } = useTranslation()
  const locale = useLocale()
  if (!hasNotes(day)) return null
  return (
    <Stack gap={4} align="flex-start">
      {day.nonWorking.map((entry) => (
        <Text key={`${entry.kind}-${entry.name}`} fz="sm">
          {entryName(entry, i18n.language)}
          {entry.part !== 'whole' && `, ${t(`worktime.period.${entry.part}`)}`}
        </Text>
      ))}
      {day.absences.map((absence, index) => (
        <Group key={index} gap="xs">
          <AbsenceLabel label={absence.label} approved />
          {absence.part !== 'whole' && (
            <Text fz="sm">
              {absence.part === 'hours'
                ? t('worktime.period.hours', { from: absence.startsAt?.slice(0, 5), to: absence.endsAt?.slice(0, 5) })
                : t(`worktime.period.${absence.part}`)}
            </Text>
          )}
        </Group>
      ))}
      {day.shortBreak && (
        <Text fz="sm" c={semantic.warning.ink}>
          {t('worktime.breaks.short', {
            rest: formatHoursMinutes(day.shortBreak.restMinutes),
            required: formatHoursMinutes(day.shortBreak.requiredMinutes),
          })}
        </Text>
      )}
      {day.breaks.map(
        (rest) =>
          rest.mark && (
            <Text key={rest.breakId} fz="sm" style={{ overflowWrap: 'anywhere' }}>
              {breakMarkText(t, rest, rest.mark, day.day, locale)}
            </Text>
          ),
      )}
      {day.presences
        .flatMap((presence) => presence.corrections)
        .map((correction, index) => (
          <Box key={index} fz="sm" style={{ overflowWrap: 'anywhere' }}>
            {correctionText(t, correction, locale)}
            {correction.reason && <div>{t('worktime.history.reason', { reason: correction.reason })}</div>}
          </Box>
        ))}
    </Stack>
  )
}

/** Plus or minus. The sign says it, the colour repeats it. */
export function Difference({ minutes, bold = false }: { minutes: number; bold?: boolean }) {
  const colour = minutes > 0 ? semantic.success.ink : minutes < 0 ? semantic.destructive.ink : undefined
  return (
    <Text component="span" fz="sm" ff={fontFamilyMono} fw={bold ? 700 : undefined} style={{ color: colour }}>
      {signedHoursMinutes(minutes)}
    </Text>
  )
}

/** What the reader may do to the day, by its `may`: give a missing end, correct, add a time nobody stamped.
 * `touch`: of a thumb's size, for the phone. */
export function DayActions({ dealershipId, userId, day, touch = false }: { dealershipId: string; userId: string; day: WorktimeDayRead; touch?: boolean }) {
  const { t } = useTranslation()
  const locale = useLocale()
  const queryClient = useQueryClient()
  const [dialog, setDialog] = useState<{ kind: 'end' | 'correct' | 'add'; day: WorktimeDayRead } | null>(null)
  const missing = day.presences.find((presence) => presence.endMissing && presence.may.complete)
  const refresh = () => void queryClient.invalidateQueries({ queryKey: worktimeKey(dealershipId) })
  const asked = dialog && dialog.kind === 'end' && dialog.day.presences.find((presence) => presence.endMissing && presence.may.complete)
  const forDialog = {
    dealershipId,
    onClose: () => setDialog(closeOnly(dialog)),
    onSaved: () => {
      setDialog(closeOnly(dialog))
      refresh()
    },
    onReload: () => {
      setDialog(null)
      refresh()
    },
  }
  const action = (kind: 'end' | 'correct' | 'add', key: string) => (
    <Button {...(touch ? { variant: 'default', h: 44 } : { variant: 'subtle', size: 'compact-sm' })} aria-label={`${t(key)}: ${dayText(day.day, locale)}`} onClick={() => setDialog({ kind, day })}>
      {t(key)}
    </Button>
  )
  return (
    <>
      <Flex gap={touch ? 'xs' : 4} direction={touch ? 'row' : 'column'} align="flex-end" wrap={touch ? 'wrap' : undefined}>
        {missing && action('end', 'worktime.days.giveEnd')}
        {day.presences.some((presence) => presence.may.correct) && action('correct', 'worktime.days.correct')}
        {day.may.add && action('add', 'worktime.days.add')}
      </Flex>
      {asked && <MissingEndDialog {...forDialog} missing={{ ...asked, day: dialog.day.day }} reasonField={asked.may.completeNeedsReason ? ReasonField : undefined} />}
      {dialog?.kind === 'correct' && <CorrectionDialog {...forDialog} day={dialog.day} />}
      {dialog?.kind === 'add' && <AddPresenceDialog {...forDialog} userId={userId} day={dialog.day} />}
    </>
  )
}
