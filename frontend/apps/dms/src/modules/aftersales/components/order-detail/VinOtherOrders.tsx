import { Alert, Button, Checkbox, Group, Loader, Stack, Text } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { Badge } from '@nexotec/ui-kit'
import type { VinOtherOrderRead } from '../../../../api/types'
import { toSwissLocale, type SupportedLanguage } from '../../../../i18n'
import { formatDateOnly } from '../../../../utils/format'
import { OrderStateBadge } from '../OrderStateBadge'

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
  const { t, i18n } = useTranslation()
  const locale = toSwissLocale(i18n.language as SupportedLanguage)
  if (loading) return <Loader size="sm" aria-label={t('serviceOrder.vin.others.loading')} />
  if (failed) {
    return (
      <Alert color="red" role="alert">
        <Stack gap="xs" align="flex-start">
          <Text size="sm">{t('serviceOrder.vin.others.loadError')}</Text>
          <Button size="xs" variant="light" onClick={onRetry}>
            {t('common.retry')}
          </Button>
        </Stack>
      </Alert>
    )
  }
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
                <Group gap="xs" wrap="wrap">
                  <Text size="sm" ff="monospace">
                    {other.orderNumber}
                  </Text>
                  <Text size="sm">{other.contactLabel}</Text>
                  <Text size="sm" c="dimmed">
                    {formatDateOnly(other.orderDate, locale)}
                  </Text>
                  <OrderStateBadge state={other.state} />
                  {other.sameStay && <Badge tone="informational">{t('serviceOrder.vin.others.sameStay')}</Badge>}
                </Group>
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
