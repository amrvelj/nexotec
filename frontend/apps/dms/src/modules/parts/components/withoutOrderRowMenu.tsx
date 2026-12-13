import { Trash2 } from 'lucide-react'
import type { RowMenuGroups } from '@nexotec/ui-kit'

type Translate = (key: string, options?: Record<string, unknown>) => string

/**
 * What can be done to a row of T11 (ADR-061; KAN-1006 PR-2): «Abschreiben», given only to a role
 * that writes off (ruling 193: the manager and the role Parts; hidden otherwise, ADR-104). «Für
 * anderen Auftrag» is chosen on the order (ADR-273), «Ins Lager nehmen» and «Zurücksenden» come
 * with KAN-1007 and KAN-966.
 */
export function buildWithoutOrderRowMenu(t: Translate, handlers: { onWriteOff?: () => void }): RowMenuGroups {
  return handlers.onWriteOff
    ? { destructive: [{ label: t('parts.withoutOrder.rowMenu.writeOff'), icon: <Trash2 size={16} />, onClick: handlers.onWriteOff }] }
    : {}
}
