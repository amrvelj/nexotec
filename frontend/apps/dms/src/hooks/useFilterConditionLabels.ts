import { useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import type { FilterCondition, FilterConditionLabels, PredicateTextParts } from '@nexotec/ui-kit'
import { toSwissLocale, type SupportedLanguage } from '../i18n'
import { formatDateOnly } from '../utils/format'

/** One entry per condition, spelled out so `tsc` refuses a map that misses
 * one (a condition added to the kit fails here, not at runtime). */
function perCondition<T>(make: (condition: FilterCondition) => T): Record<FilterCondition, T> {
  return {
    contains: make('contains'),
    equals: make('equals'),
    notEquals: make('notEquals'),
    is: make('is'),
    isNot: make('isNot'),
    greaterThan: make('greaterThan'),
    lessThan: make('lessThan'),
    atLeast: make('atLeast'),
    atMost: make('atMost'),
    today: make('today'),
    thisWeek: make('thisWeek'),
    thisMonth: make('thisMonth'),
    thisYear: make('thisYear'),
    inTheLastDays: make('inTheLastDays'),
    moreThanDaysAgo: make('moreThanDaysAgo'),
    between: make('between'),
    on: make('on'),
    before: make('before'),
    after: make('after'),
    onOrAfter: make('onOrAfter'),
    onOrBefore: make('onOrBefore'),
    in: make('in'),
    isEmpty: make('isEmpty'),
  }
}

/**
 * The condition names and a filter's text in the user's UI language — every grid's chips
 * (`gridFilterChips`) and its saved views take these, so the kit ships no English of its own
 * (KAN-364). The condition names and a filter's text are one key per condition, so each language
 * keeps its own word order (KAN-415).
 */
export function useFilterConditionLabels(): FilterConditionLabels {
  const { t, i18n } = useTranslation()
  return useMemo(
    () => ({
      conditions: perCondition((c) => t(`common.filterBuilder.conditions.${c}`)),
      // `count` picks the plural form of the two N-days texts; the other
      // conditions have none and ignore it.
      predicateText: perCondition(
        (c) =>
          ({ field, value, days }: PredicateTextParts) =>
            t(`common.filterBuilder.predicateText.${c}`, { field, value, days, count: days })
      ),
      booleanTrue: (field: string) => t('common.filterBuilder.booleanTrue', { field }),
      booleanFalse: (field: string) => t('common.filterBuilder.booleanFalse', { field }),
      selectedCount: (count: number) => t('common.filterBuilder.selectedCount', { count }),
      emptyValue: t('common.filterBuilder.emptyValue'),
      // KAN-461: «am», «vor», «nach» a day read as the grid shows a day.
      formatDay: (isoDay: string) => formatDateOnly(isoDay, toSwissLocale(i18n.language as SupportedLanguage)),
    }),
    [t, i18n.language]
  )
}
