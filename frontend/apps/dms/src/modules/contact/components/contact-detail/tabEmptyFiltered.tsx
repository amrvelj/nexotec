import type { ReactNode } from 'react'
import { Button } from '@mantine/core'
import type { EmptyStateConfig } from '@nexotec/ui-kit'

type Translate = (key: string) => string

/** KAN-1207 (UIR-04): what a Contact 360 tab says when its filters leave no row — one wording for every
 * tab, with «Filter zurücksetzen» clearing them (the toolbar's «Alle» does the same). */
export function tabEmptyFiltered(t: Translate, { icon, onClear }: { icon: ReactNode; onClear: () => void }): EmptyStateConfig {
  return {
    icon,
    title: t('contactDetail.emptyFiltered.title'),
    description: t('contactDetail.emptyFiltered.description'),
    action: (
      <Button size="xs" variant="default" onClick={onClear}>
        {t('contactDetail.emptyFiltered.action')}
      </Button>
    ),
  }
}
