import { Fragment } from 'react'
import { Paper, Text } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { semantic } from '@nexotec/ui-kit'
import type { WorktimeAbsencePreview } from '../../../api/types'
import { toSwissLocale, type SupportedLanguage } from '../../../i18n'
import { apiRefusalText } from '../../../shared/apiRefusal'
import { entryName } from '../../../shared/displayNames'
import { dayText } from '../dayText'
import { periodText } from '../period'
import { AbsenceLabel } from './AbsenceLabel'

type Skipped = WorktimeAbsencePreview['skipped'][number]
/** A series over two years meets many holidays: so many are named, the rest are counted. */
const NAMED = 4

/** What the absence would be, before it is sent (Z.05, FR-Z-15): the days it takes, which holidays do not
 * count, who of the department is away then, and what stands in its way. All of it the server's answer. */
export function AbsencePreview({ preview, error }: { preview: WorktimeAbsencePreview | undefined; error: unknown }) {
  const { t, i18n } = useTranslation()
  const locale = toSwissLocale(i18n.language as SupportedLanguage)
  if (error) {
    return (
      <Text fz="sm" c="red" role="status">
        {apiRefusalText(t, error, 'worktime.preview.error')}
      </Text>
    )
  }
  if (!preview) return null

  const days = preview.days === null ? null : Number(preview.days)
  const free = preview.skipped.filter((day) => day.cause === 'public_holiday' || day.cause === 'extra_free_day')
  const count = (cause: Skipped['cause']) => preview.skipped.filter((day) => day.cause === cause).length
  const noWork = count('no_work')
  const other = count('other_absence')
  const holiday = ({ day, part, name, nameTranslations }: Skipped) =>
    t('worktime.preview.holiday', {
      day: part === 'whole' ? dayText(day, locale, false) : `${dayText(day, locale, false)} (${t(`worktime.period.${part}`)})`,
      name: name === null ? t('worktime.preview.freeDay') : entryName({ name, nameTranslations }, i18n.language),
    })
  const sentences = [
    ...free.slice(0, NAMED).map(holiday),
    free.length > NAMED && t('worktime.preview.moreHolidays', { count: free.length - NAMED }),
    noWork > 0 && t('worktime.preview.noWork', { count: noWork }),
    other > 0 && t('worktime.preview.otherAbsence', { count: other }),
    preview.hint === 'hours_unknown' && t('worktime.preview.hoursUnknown'),
    preview.hint === 'holidays_unknown' && t('worktime.preview.holidaysUnknown'),
  ].filter((sentence) => typeof sentence === 'string')

  const { text, surface, border } = semantic.informational
  return (
    <Paper withBorder radius="md" p="sm" role="status" style={{ background: surface, borderColor: border, color: text }}>
      <Text fz="sm">
        {days !== null && <strong>{t(preview.takesHolidayDays ? 'worktime.preview.holidayDays' : 'worktime.preview.days', { count: days })}</strong>} {sentences.join(' ')}
      </Text>
      {preview.department !== null && preview.awayColleagues.length > 0 && (
        <Text fz="sm">
          {t('worktime.preview.away', { department: preview.department })}{' '}
          {preview.awayColleagues.map((colleague, index) => (
            <Fragment key={index}>
              {index > 0 && ', '}
              {colleague.userLabel} (<AbsenceLabel plain label={colleague.label} />)
            </Fragment>
          ))}
        </Text>
      )}
      {preview.overlaps && (
        <Text fz="sm" fw={600}>
          {t('worktime.preview.overlaps', {
            period: periodText(t, { ...preview.overlaps, weekdays: null, excludedDays: [], part: 'whole', startsAt: null, endsAt: null }, locale),
          })}
        </Text>
      )}
    </Paper>
  )
}
