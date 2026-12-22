import { useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import type { GridToolbarLabels } from '@nexotec/ui-kit'
import { useColumnPanelLabels } from './useColumnPanelLabels'

/**
 * The toolbar line's strings (ADR-377 (1), KAN-1204) in the user's UI language — a list on the
 * kit's `GridToolbar` takes these, so the kit ships no text of its own (KAN-364). The column
 * chooser inside «Ansicht» keeps the Columns panel's strings. A user's own views (KAN-1284) reuse the
 * words of saving a view that exist; the menu's are the toolbar's own.
 */
export function useGridToolbarLabels(): GridToolbarLabels {
  const { t } = useTranslation()
  const columnPanel = useColumnPanelLabels()
  return useMemo(() => {
    const { trigger: _trigger, ...columnChooser } = columnPanel
    return {
      views: t('common.gridToolbar.views'),
      // The count arrives formatted («≥ 10'000»): `shown`, not `count`, so no formatter runs on it twice.
      viewWithCount: (label: string, shown: string) => t('common.gridToolbar.viewWithCount', { label, shown }),
      filter: t('common.gridToolbar.filter'),
      filterWithCount: (count: number) => t('common.gridToolbar.filterWithCount', { count }),
      view: t('common.gridToolbar.view'),
      rowHeight: t('common.gridToolbar.rowHeight'),
      compact: t('common.gridToolbar.compact'),
      roomy: t('common.gridToolbar.roomy'),
      columns: t('common.gridToolbar.columns'),
      refresh: t('common.refresh'),
      columnChooser,
      ownViews: {
        saveView: t('common.viewsAndFilters.confirmSaveView'),
        namePlaceholder: t('common.viewsAndFilters.savePlaceholder'),
        save: t('common.save'),
        actions: (name: string) => t('common.gridToolbar.ownViews.actions', { name }),
        defaultName: (name: string) => t('common.gridToolbar.ownViews.defaultName', { name }),
        setDefault: t('common.gridToolbar.ownViews.setDefault'),
        unsetDefault: t('common.gridToolbar.ownViews.unsetDefault'),
        delete: t('common.gridToolbar.ownViews.delete'),
        deleteQuestion: (name: string) => t('common.gridToolbar.ownViews.deleteQuestion', { name }),
        cancel: t('common.cancel'),
      },
      // The chips line (KAN-1204 PR 3e), the drawing's words.
      removeFilter: (field: string) => t('common.gridToolbar.removeFilter', { field }),
      clearAllFilters: t('common.gridToolbar.clearAllFilters'),
    }
  }, [t, columnPanel])
}
