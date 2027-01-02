import { Text } from '@mantine/core'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { LIVE_QUERY } from '../../../api/queryClient'
import type { WorktimeDayRead } from '../../../api/types'
import { wallClock, zurichToday } from '../../../shared/zurichTime'
import { personDaysQuery, TODAY_READ_AGAIN_MS } from '../dayQueries'
import { useMyStamp } from '../myStamp'
import { DayNotes } from './DayParts'
import { PhoneDayCard, PhoneDayTimes } from './PhoneDay'

/**
 * «Heute» on the phone, below the stamp and for who stamps. Above the technician's work (Z.12) it is the working
 * time of today and what is different about the day, which moves by no clock. In «Meine Zeit» (Z.13, `full`) it has
 * the times and the sum up to now too, read again each minute as on the desk.
 */
export function PhoneToday({ full = false }: { full?: boolean }) {
  const { t } = useTranslation()
  const { dealershipId, userId, state } = useMyStamp()
  const now = zurichToday()
  const stamps = !!state && (state.stamps || state.open !== null)
  const read = useQuery({
    ...personDaysQuery(dealershipId, userId, now, now, { poll: true }),
    ...LIVE_QUERY,
    enabled: stamps,
    refetchInterval: full && TODAY_READ_AGAIN_MS,
  })
  if (!stamps) return null
  const sumOf = (day: WorktimeDayRead) =>
    day.presences.some((presence) => presence.endedAt === null)
      ? t('worktime.phone.untilNow', { time: wallClock(new Date(read.dataUpdatedAt)).time })
      : t('worktime.today.title')
  return (
    <PhoneDayCard title={t('worktime.today.title')} read={read}>
      {(day) => (
        <>
          <Text fz="sm">{hoursText(day)}</Text>
          {full ? (
            <PhoneDayTimes dealershipId={dealershipId} userId={userId} day={day} sum={sumOf(day)} />
          ) : (
            <DayNotes day={{ ...day, presences: [], breaks: [], shortBreak: null }} />
          )}
        </>
      )}
    </PhoneDayCard>
  )

  function hoursText(day: WorktimeDayRead): string {
    // A free day keeps the hours of its pattern and has no target.
    if (day.hours.length === 0 || day.targetMinutes === 0) return t('worktime.phone.noHours')
    const times = day.hours.map(({ startsAt, endsAt }) => t('worktime.phone.span', { from: startsAt.slice(0, 5), to: endsAt.slice(0, 5) }))
    return t('worktime.phone.hours', { times: times.join(', ') })
  }
}
