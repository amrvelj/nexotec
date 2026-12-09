import { Contact, ExternalLink, Pencil } from 'lucide-react'
import type { RowMenuAction, RowMenuGroups } from '@nexotec/ui-kit'

type Translate = (key: string, options?: Record<string, unknown>) => string

export interface SupplierMenuHandlers {
  /** T14's rows: open T15. */
  onOpen?: () => void
  /** Given only to a role that changes what Parts keeps about a supplier (ruling 204; hidden, ADR-104). */
  onEdit?: () => void
  onOpenContact: () => void
}

/**
 * What can be done to a supplier (ADR-061): T14's row menu and T15's overflow. A contact that lost the role «supplier»
 * keeps what Parts holds, readable and not changeable (ADR-267): the edit is shown disabled with the
 * reason — its state, not the role's right.
 */
export function buildSupplierRowMenu(t: Translate, supplier: { isSupplier: boolean }, handlers: SupplierMenuHandlers): RowMenuGroups {
  const edit: RowMenuAction[] = []
  if (handlers.onEdit) {
    edit.push({
      label: t('parts.supplier.edit'),
      icon: <Pencil size={16} />,
      onClick: handlers.onEdit,
      shortcut: 'edit',
      disabled: !supplier.isSupplier,
      disabledReason: supplier.isSupplier ? undefined : t('parts.supplier.notSupplier'),
    })
  }
  return {
    navigate: [
      ...(handlers.onOpen ? [{ label: t('parts.supplier.open'), icon: <ExternalLink size={16} />, onClick: handlers.onOpen }] : []),
      { label: t('parts.supplier.openContact'), icon: <Contact size={16} />, onClick: handlers.onOpenContact },
    ],
    ...(edit.length > 0 ? { edit } : {}),
  }
}
