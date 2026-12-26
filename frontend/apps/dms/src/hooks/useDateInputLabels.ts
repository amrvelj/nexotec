import { useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import type { DateInputLabels, TimeInputLabels } from '@nexotec/ui-kit'
import type { SupportedLanguage } from '../i18n'

/** KAN-1045: the kit's date field in the user's UI language: its texts, and the language its calendar
 * writes months and days in. */
export function useDateInputLabels(): DateInputLabels {
  const { t, i18n } = useTranslation()
  return useMemo(
    () => ({
      language: i18n.language as SupportedLanguage,
      placeholder: t('common.dateInput.placeholder'),
      invalid: t('common.dateInput.invalid'),
      openCalendar: t('common.dateInput.openCalendar'),
      calendar: t('common.dateInput.calendar'),
      calendarUnavailable: t('common.dateInput.calendarUnavailable'),
      previousMonth: t('common.dateInput.previousMonth'),
      nextMonth: t('common.dateInput.nextMonth'),
      previousYear: t('common.dateInput.previousYear'),
      nextYear: t('common.dateInput.nextYear'),
      previousDecade: t('common.dateInput.previousDecade'),
      nextDecade: t('common.dateInput.nextDecade'),
    }),
    [t, i18n.language],
  )
}

export function useTimeInputLabels(): TimeInputLabels {
  const { t } = useTranslation()
  return useMemo(() => ({ placeholder: t('common.timeInput.placeholder'), invalid: t('common.timeInput.invalid') }), [t])
}
