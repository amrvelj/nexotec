import { useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import type { ColumnChooserLabels } from '@nexotec/ui-kit'

/**
 * The column chooser's strings in the user's UI language — the toolbar line's «Ansicht» holds the
 * kit's `ColumnChooser` and takes these, so the kit ships no English of its own (KAN-362).
 */
export function useColumnChooserLabels(): ColumnChooserLabels {
  const { t } = useTranslation()
  return useMemo(
    () => ({
      search: t('common.columnPanel.search'),
      reset: t('common.columnPanel.reset'),
      // KAN-946 (FR-UI-02): the three presets on every list.
      presets: {
        group: t('common.columnPanel.presets'),
        all: t('common.columnPanel.preset.all'),
        none: t('common.columnPanel.preset.none'),
        default: t('common.columnPanel.preset.default'),
      },
      lockedTooltip: t('common.columnPanel.lockedTooltip'),
      pin: t('common.columnPanel.pin'),
      unpin: t('common.columnPanel.unpin'),
      moveUp: (label: string) => t('common.columnPanel.moveUp', { label }),
      moveDown: (label: string) => t('common.columnPanel.moveDown', { label }),
      // ADR-377 (6), KAN-1204 PR 4b: shown only on a list with automatic columns.
      automatic: {
        auto: t('common.columnPanel.automatic.auto'),
        own: t('common.columnPanel.automatic.own'),
        reset: t('common.columnPanel.automatic.reset'),
        leftOut: t('common.columnPanel.automatic.leftOut'),
      },
    }),
    [t]
  )
}
