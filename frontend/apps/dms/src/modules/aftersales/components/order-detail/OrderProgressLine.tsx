import { useTranslation } from 'react-i18next'
import { Badge, ProgressLine } from '@nexotec/ui-kit'
import type { ServiceOrderRead } from '../../../../api/types'
import { orderProgress } from '../../serviceOrderProgress'
import { OrderStateBadge } from '../OrderStateBadge'

/** KAN-1266 (ADR-380 (9)): the order's seven steps under its header (`orderProgress`); a cancelled
 *  order and a no-show show the line grey, with that state's badge. */
export function OrderProgressLine({ order }: { order: ServiceOrderRead }) {
  const { t } = useTranslation()
  const { steps, ended } = orderProgress(order)
  return (
    <ProgressLine
      label={t('serviceOrderPage.progress.label')}
      steps={steps.map(({ id, state }) => ({
        id,
        label: t(`serviceOrderPage.progress.steps.${id}`),
        state,
        stateLabel: t(`serviceOrderPage.progress.state.${state}`),
      }))}
      muted={ended !== null}
      badge={
        ended === 'cancelled' ? (
          <OrderStateBadge state={order.state} />
        ) : ended === 'noShow' ? (
          <Badge tone="destructive">{t('serviceOrder.noShow.badge')}</Badge>
        ) : undefined
      }
    />
  )
}
