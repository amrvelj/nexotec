import { useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import type { GridToolbarLabels } from '@nexotec/ui-kit'
import { useColumnPanelLabels } from './useColumnPanelLabels'

/**
 * The toolbar line's strings (ADR-377 (1), KAN-1204) in the user's UI language — a list on the
 * kit's `GridToolbar` takes these, so the kit ships no text of its own (KAN-364). The column
 * chooser inside «Ansicht» keeps the Columns panel's strings.
 */
export function useGridToolbarLabels(): GridToolbarLabels {
  const { t } = useTranslation()
  const columnPanel = useColumnPanelLabels()
  return useMemo(() => {
    const { trigger: _trigger, ...columnChooser } = columnPanel
    return {
      views: t('common.gridToolbar.views'),
      viewWithCount: (label: string, count: string) => t('common.gridToolbar.viewWithCount', { label, count }),
      filter: t('common.gridToolbar.filter'),
      filterWithCount: (count: number) => t('common.gridToolbar.filterWithCount', { count }),
      view: t('common.gridToolbar.view'),
      rowHeight: t('common.gridToolbar.rowHeight'),
      compact: t('common.gridToolbar.compact'),
      roomy: t('common.gridToolbar.roomy'),
      columns: t('common.gridToolbar.columns'),
      refresh: t('common.refresh'),
      columnChooser,
    }
  }, [t, columnPanel])
}
