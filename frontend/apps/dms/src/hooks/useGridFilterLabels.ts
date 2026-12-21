import { useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import type { GridFilterPanelLabels, HeadingFilters } from '@nexotec/ui-kit'

/**
 * «Filter»'s field list (`GridFilterPanel`) in the user's UI language (ADR-377 (2), KAN-1204 PR 3d):
 * «Filtern nach», a filtered field read out «Status, gefiltert». The kit ships no text (KAN-364).
 */
export function useGridFilterPanelLabels(): GridFilterPanelLabels {
  const { t } = useTranslation()
  return useMemo(
    () => ({
      filterBy: t('common.gridFilter.filterBy'),
      filtered: (field: string) => t('common.gridFilter.filtered', { field }),
    }),
    [t],
  )
}

/** A heading's filter sign (`DataGrid`'s `headingFilters.labels`), the drawing's words: «Filtern,
 * sortieren, ausblenden: Status»; on a filtered column «Filter ändern: Status». */
export function useHeadingFilterLabels(): HeadingFilters['labels'] {
  const { t } = useTranslation()
  return useMemo(
    () => ({
      open: (column: string) => t('common.gridFilter.headingOpen', { column }),
      change: (column: string) => t('common.gridFilter.headingChange', { column }),
    }),
    [t],
  )
}
