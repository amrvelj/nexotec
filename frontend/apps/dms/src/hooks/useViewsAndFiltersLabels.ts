import { useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import type { FilterCondition, PredicateTextParts, ViewsAndFiltersLabels } from '@nexotec/ui-kit'
import { toSwissLocale, type SupportedLanguage } from '../i18n'
import { formatDateOnly } from '../utils/format'
import { useDateInputLabels } from './useDateInputLabels'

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
 * The views-and-filters panel's strings in the user's UI language, its
 * Filter Builder's included — every grid's `ViewsAndFilters` takes these, so
 * the kit ships no English of its own (KAN-364). The condition names and a
 * saved filter's text are one key per condition, so each language keeps its
 * own word order (KAN-415).
 */
export function useViewsAndFiltersLabels(): ViewsAndFiltersLabels {
  const { t, i18n } = useTranslation()
  const dateInput = useDateInputLabels()
  return useMemo(
    () => ({
      viewsHeading: t('common.viewsAndFilters.viewsHeading'),
      saveCurrentView: t('common.viewsAndFilters.saveCurrentView'),
      savePlaceholder: t('common.viewsAndFilters.savePlaceholder'),
      confirmSaveView: t('common.viewsAndFilters.confirmSaveView'),
      manageFiltersHeading: t('common.viewsAndFilters.manageFiltersHeading'),
      reset: t('common.viewsAndFilters.reset'),
      setDefault: t('common.viewsAndFilters.setDefault'),
      unsetDefault: t('common.viewsAndFilters.unsetDefault'),
      deleteView: t('common.viewsAndFilters.deleteView'),
      viewChanged: t('common.viewsAndFilters.viewChanged'),
      filters: {
        addFilter: t('common.filterBuilder.addFilter'),
        save: t('common.save'),
        cancel: t('common.cancel'),
        matchCount: (count: number) => t('common.filterBuilder.matchCount', { count }),
        editFilter: t('common.filterBuilder.editFilter'),
        deleteFilter: t('common.filterBuilder.deleteFilter'),
        dayCount: t('common.filterBuilder.dayCount'),
        invalidDayCount: (min: number, max: number) => t('common.filterBuilder.invalidDayCount', { min, max }),
        day: t('common.filterBuilder.day'),
        dateInput,
        rangeFrom: t('common.filterBuilder.rangeFrom'),
        rangeTo: t('common.filterBuilder.rangeTo'),
        invalidRange: t('common.filterBuilder.invalidRange'),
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
      },
    }),
    [t, i18n.language, dateInput]
  )
}
