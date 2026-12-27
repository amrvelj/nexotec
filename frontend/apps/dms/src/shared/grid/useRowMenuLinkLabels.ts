import { useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import type { RowMenuLinkLabels } from '@nexotec/ui-kit'

/**
 * § FR-UI-05 (KAN-947) — the row menu's «In neuem Tab öffnen» and «Link kopieren» in the user's
 * UI language, for a grid's `rowMenuLinkLabels` or a `RowMenu`'s `link`.
 */
export function useRowMenuLinkLabels(): RowMenuLinkLabels {
  const { t } = useTranslation()
  return useMemo(
    () => ({
      openInNewTab: t('common.rowMenuLink.openInNewTab'),
      copyLink: t('common.rowMenuLink.copyLink'),
      linkCopied: t('common.rowMenuLink.linkCopied'),
    }),
    [t]
  )
}
