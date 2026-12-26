import { Checkbox, Loader, Stack, Text } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import type { VinCorrectionOrderRead } from '../../../../api/types'
import { VinOrderLine, VinOrdersLoadError } from './VinOtherOrders'

/**
 * KAN-935: the other orders «VIN korrigieren» reaches. Those naming the car the VIN was entered on move
 * with it, said without a choice; a further order with the current VIN, of this stay or of an earlier visit,
 * is ticked by the desk — unticked, it is the car's with that VIN and the two are told apart. Nothing is
 * shown when there is no other order.
 */
export function VinCorrectionOrders({
  orders,
  loading,
  failed,
  following,
  onToggle,
  onRetry,
}: {
  orders: VinCorrectionOrderRead[] | undefined
  loading: boolean
  failed: boolean
  following: ReadonlySet<string> | null
  onToggle: (id: string) => void
  onRetry: () => void
}) {
  const { t } = useTranslation()
  if (loading) return <Loader size="sm" aria-label={t('serviceOrder.vinCorrection.orders.loading')} />
  if (failed) return <VinOrdersLoadError text={t('serviceOrder.vinCorrection.orders.loadError')} onRetry={onRetry} />
  const always = orders?.filter((order) => order.alwaysFollows) ?? []
  const chosen = orders?.filter((order) => !order.alwaysFollows) ?? []
  return (
    <>
      {always.length > 0 && (
        <Stack gap="xs" data-testid="vin-correction-follow">
          <Text size="sm" fw={600}>
            {t('serviceOrder.vinCorrection.orders.follow')}
          </Text>
          {always.map((order) => (
            <VinOrderLine key={order.id} order={order} />
          ))}
        </Stack>
      )}
      {chosen.length > 0 && (
        <Stack gap="xs" data-testid="vin-correction-choose">
          <Text size="sm" fw={600}>
            {t('serviceOrder.vinCorrection.orders.choose')}
          </Text>
          <Text size="sm" c="dimmed">
            {t('serviceOrder.vinCorrection.orders.chooseHint')}
          </Text>
          {chosen.map((order) => {
            const follows = following?.has(order.id) ?? order.proposed
            return (
              <Stack key={order.id} gap={2}>
                <Checkbox checked={follows} onChange={() => onToggle(order.id)} label={<VinOrderLine order={order} />} />
                {!follows && (
                  <Text size="xs" c="orange" pl={30} data-testid="vin-correction-apart">
                    {t('serviceOrder.vinCorrection.orders.apart')}
                  </Text>
                )}
              </Stack>
            )
          })}
        </Stack>
      )}
    </>
  )
}
