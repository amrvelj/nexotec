import type { ReactNode } from 'react'
import { Alert, Button, Checkbox, Group, Loader, Stack, Text } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { Badge } from '@nexotec/ui-kit'
import type { VinOtherOrderRead } from '../../../../api/types'
import { toSwissLocale, type SupportedLanguage } from '../../../../i18n'
import { formatDateOnly } from '../../../../shared/format'
import { OrderStateBadge } from '../OrderStateBadge'

/** An order as «VIN eintragen» and «VIN korrigieren» list it: number, contact, date and state; the plate
 * its car was typed with where the desk tells two cars apart by it. */
export function VinOrderLine({
  order,
  children,
}: {
  order: Pick<VinOtherOrderRead, 'orderNumber' | 'contactLabel' | 'orderDate' | 'state'> & { plate?: string | null }
  children?: ReactNode
}) {
  const { i18n } = useTranslation()
  return (
    <Group gap="xs" wrap="wrap">
      <Text size="sm" ff="monospace">
        {order.orderNumber}
      </Text>
      <Text size="sm">{order.contactLabel}</Text>
      <Text size="sm" c="dimmed">
        {formatDateOnly(order.orderDate, toSwissLocale(i18n.language as SupportedLanguage))}
      </Text>
      {order.plate && <Badge tone="slate">{order.plate}</Badge>}
      <OrderStateBadge state={order.state} />
      {children}
    </Group>
  )
}

/** The list could not be read: nothing is sent unseen, and it is read again on request. */
export function VinOrdersLoadError({ text, onRetry }: { text: string; onRetry: () => void }) {
  const { t } = useTranslation()
  return (
    <Alert color="red" role="alert">
      <Stack gap="xs" align="flex-start">
        <Text size="sm">{text}</Text>
        <Button size="xs" variant="light" onClick={onRetry}>
          {t('common.retry')}
        </Button>
      </Stack>
    </Alert>
  )
}

/**
 * The list, ticked: an unticked order is another car — it keeps «VIN fehlt», and one held by the same
 * stay leaves it (ADR-242 T16). Nothing is shown when the car has no other order before its VIN.
 */
export function VinOtherOrdersChecklist({
  others,
  loading,
  failed,
  ticked,
  onToggle,
  onRetry,
}: {
  others: VinOtherOrderRead[] | undefined
  loading: boolean
  failed: boolean
  ticked: Set<string> | null
  onToggle: (id: string) => void
  onRetry: () => void
}) {
  const { t } = useTranslation()
  if (loading) return <Loader size="sm" aria-label={t('serviceOrder.vin.others.loading')} />
  if (failed) return <VinOrdersLoadError text={t('serviceOrder.vin.others.loadError')} onRetry={onRetry} />
  if (!others || others.length === 0) return null
  return (
    <Stack gap="xs" data-testid="vin-other-orders">
      <Text size="sm" fw={600}>
        {t('serviceOrder.vin.others.title')}
      </Text>
      <Text size="sm" c="dimmed">
        {t('serviceOrder.vin.others.hint')}
      </Text>
      {others.map((other) => {
        const isTicked = ticked?.has(other.id) ?? true
        return (
          <Stack key={other.id} gap={2}>
            <Checkbox
              checked={isTicked}
              onChange={() => onToggle(other.id)}
              label={
                <VinOrderLine order={other}>
                  {other.sameStay && <Badge tone="informational">{t('serviceOrder.vin.others.sameStay')}</Badge>}
                </VinOrderLine>
              }
            />
            {!isTicked && (
              <Text size="xs" c="orange" pl={30} data-testid="vin-other-order-apart">
                {other.sameStay ? t('serviceOrder.vin.others.apartLeavesStay') : t('serviceOrder.vin.others.apart')}
              </Text>
            )}
          </Stack>
        )
      })}
    </Stack>
  )
}
