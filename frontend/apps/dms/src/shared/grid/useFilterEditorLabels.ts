import { useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import type { FilterEditorLabels } from '@nexotec/ui-kit'
import { useDateInputLabels } from '../useDateInputLabels'

/**
 * The one filter editor's strings (ADR-377 (2), KAN-1204) in the user's UI language — a list on
 * the kit's `FilterEditor` takes these, so the kit ships no text of its own (KAN-364). The drawing's
 * words: «↑ A bis Z», «mindestens», «Nur leere», «Spalte ausblenden».
 */
export function useFilterEditorLabels(): FilterEditorLabels {
  const { t } = useTranslation()
  const dateInput = useDateInputLabels()
  return useMemo(
    () => ({
      close: t('common.filterEditor.close'),
      back: t('common.filterEditor.back'),
      sort: t('common.filterEditor.sort'),
      sortAscending: {
        text: t('common.filterEditor.sortAscending.text'),
        number: t('common.filterEditor.sortAscending.number'),
        date: t('common.filterEditor.sortAscending.date'),
        rank: t('common.filterEditor.sortAscending.rank'),
      },
      sortDescending: {
        text: t('common.filterEditor.sortDescending.text'),
        number: t('common.filterEditor.sortDescending.number'),
        date: t('common.filterEditor.sortDescending.date'),
        rank: t('common.filterEditor.sortDescending.rank'),
      },
      values: t('common.filterEditor.values'),
      atLeast: t('common.filterEditor.atLeast'),
      atMost: t('common.filterEditor.atMost'),
      rangeTo: t('common.filterEditor.rangeTo'),
      dateHint: t('common.filterEditor.dateHint'),
      dateInput,
      invalidRange: t('common.filterBuilder.invalidRange'),
      contains: t('common.filterEditor.contains'),
      containsLabel: (field: string) => t('common.filterEditor.containsLabel', { field }),
      onlyEmpty: t('common.filterEditor.onlyEmpty'),
      emptyValue: t('common.filterBuilder.emptyValue'),
      yes: t('common.yes'),
      no: t('common.no'),
      removeFilter: t('common.filterEditor.removeFilter'),
      hideColumn: t('common.filterEditor.hideColumn'),
    }),
    [t, dateInput],
  )
}
