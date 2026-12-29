import { AlertTriangle } from 'lucide-react'
import { Button } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { radius, semantic, spacing, type RowMenuAction } from '@nexotec/ui-kit'
import type { BlockingCondition } from '../../../../api/types'
import { blockingConditionText } from './blockingConditionText'

/**
 * § Publishing tab — blocking conditions are computed and NAMED BEFORE
 * SEND using the marketplace's own field name (ADR-062), shown as it is.
 * Confirmed verbatim against the live reference prototype's own banner.
 */
export function BlockingConditionBanner({
  conditions,
  fieldActions = {},
}: {
  conditions: BlockingCondition[]
  /** KAN-934: the way out of a condition, by its field — the stock row
   * menu's own action (ADR-061), never a second definition. A disabled one
   * shows its reason instead of a button; a hidden one (the role) is absent.
   * One action for several fields (no make and no model) is offered once. */
  fieldActions?: Partial<Record<string, RowMenuAction>>
}) {
  const { t } = useTranslation()
  if (conditions.length === 0) return null

  return (
    <div
      style={{
        display: 'flex',
        flexDirection: 'column',
        gap: spacing.xs,
        padding: spacing.md,
        borderRadius: radius.md,
        backgroundColor: semantic.destructive.surface,
        border: `1px solid ${semantic.destructive.border}`,
        color: semantic.destructive.text,
      }}
    >
      <div style={{ display: 'flex', alignItems: 'center', gap: spacing.xs, fontWeight: 600 }}>
        <AlertTriangle size={16} />
        <span>{t('stockDetail.publishing.blockingBannerTitle', { count: conditions.length })}</span>
      </div>
      <ul style={{ margin: 0, paddingLeft: 20 }}>
        {conditions.map((c, index) => {
          const own = fieldActions[c.field]
          const offeredBefore = conditions.slice(0, index).some((earlier) => fieldActions[earlier.field] === own)
          const action = offeredBefore ? undefined : own
          return (
            <li key={c.field}>
              <strong>{c.field}</strong> — {blockingConditionText(t, c.field, c.code)}
              {action && !action.disabled && (
                <Button variant="subtle" size="compact-sm" ml="xs" leftSection={action.icon} onClick={action.onClick}>
                  {action.label}
                </Button>
              )}
              {action?.disabled && action.disabledReason && <span> ({action.disabledReason})</span>}
            </li>
          )
        })}
      </ul>
    </div>
  )
}
