import { Fragment, type ReactNode } from 'react'
import { Text } from '@mantine/core'
import { Trans, useTranslation } from 'react-i18next'
import { HistoryList, HistoryRow } from '@nexotec/ui-kit'
import type { WorktimeAbsenceHistoryRead } from '../../../api/types'
import { toSwissLocale, type SupportedLanguage } from '../../../i18n'
import { formatDate } from '../../../shared/format'
import { periodText, samePeriod } from '../period'
import { AbsenceLabel } from './AbsenceLabel'

/** What happened to an absence, in order: who did what, and what it changed. */
export function AbsenceHistory({ history }: { history: WorktimeAbsenceHistoryRead[] }) {
  const { t, i18n } = useTranslation()
  const locale = toSwissLocale(i18n.language as SupportedLanguage)
  const changesOf = ({ occasion, details }: WorktimeAbsenceHistoryRead, before: WorktimeAbsenceHistoryRead | undefined): ReactNode[] => [
    // Of a change that is asked for: what it asks.
    occasion === 'change_requested' &&
      details.change &&
      (details.change.period ? t('worktime.history.asks', { period: periodText(t, details.change.period, locale) }) : t('worktime.history.asksCancellation')),
    details.categoryChanged && (
      <Trans key="category" i18nKey="worktime.history.category" components={{ name: <AbsenceLabel plain label={details.category} /> }} />
    ),
    before && !samePeriod(before.details.period, details.period) && t('worktime.history.period', { period: periodText(t, details.period, locale) }),
    details.noteChanged && t('worktime.history.note'),
    details.refusalReason && t('worktime.history.reason', { reason: details.refusalReason }),
  ]
  return (
    <section aria-label={t('worktime.history.title')}>
      <Text fz="sm" fw={600} mb={4}>
        {t('worktime.history.title')}
      </Text>
      <HistoryList>
        {history.map((entry, index) => (
          <HistoryRow key={index} date={formatDate(entry.happenedAt, locale)}>
            {t(`worktime.history.occasions.${entry.occasion}`, { name: entry.actorName })}
            {changesOf(entry, history[index - 1])
              .filter(Boolean)
              .map((change, at) => (
                <Fragment key={at}> {change}</Fragment>
              ))}
          </HistoryRow>
        ))}
      </HistoryList>
    </section>
  )
}
