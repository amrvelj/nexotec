import type { ReactNode } from 'react'
import { Button, Group, Paper, Stack, Text } from '@mantine/core'
import { Car } from 'lucide-react'
import { Link } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { slate } from '@nexotec/ui-kit'
import type { ServiceOrderRead, StayPaymentRead } from '../../../../api/types'
import { toSwissLocale, type SupportedLanguage } from '../../../../i18n'
import { formatNumber } from '../../../../shared/format'
import { clockDateTime } from '../../phone/workshopTime'
import { serviceOrderHref } from '../../serviceOrderOptions'
import { PaymentRecord } from './HandoverPayment'

function Row({ label, children, testId }: { label: string; children: ReactNode; testId?: string }) {
  return (
    <Group justify="space-between" py={8} style={{ borderBottom: `1px solid ${slate[1]}` }} wrap="nowrap" data-testid={testId}>
      <Text size="sm" c={slate[5]}>
        {label}
      </Text>
      <Text size="sm" ta="right">
        {children}
      </Text>
    </Group>
  )
}

/**
 * D3 «Annahme» (KAN-813 criterion 6): the arrival of the car — who received
 * it, when and how — the mileage (flagged when lower than the last, check
 * 22), key tag, parking place, the remark, and every order the stay holds
 * (check 23). Without a stay, the way to «Fahrzeug ist da». KAN-817: once the car left, the
 * departure as stored — when, who recorded it, how, who took it, the key, the mileage, the payment
 * (KAN-1005: amount, method, who took it and when, each correction beneath; a handover from before
 * reads «recorded as a tick, amount not known»).
 */
export function ReceptionTab({
  order,
  onArrive,
  onCorrectPayment,
}: {
  order: ServiceOrderRead
  /** Omitted when «Fahrzeug ist da» is not open to this user or this order. */
  onArrive?: () => void
  /** Omitted when the user may not correct a payment (KAN-1005). */
  onCorrectPayment?: (payment: StayPaymentRead) => void
}) {
  const { t, i18n } = useTranslation()
  const locale = toSwissLocale(i18n.language as SupportedLanguage)
  const stay = order.stay

  if (!stay) {
    return (
      <Paper withBorder radius="md" p="md">
        <Stack gap="sm" align="flex-start">
          <Text size="sm" c="dimmed">
            {t(order.state === 'cancelled' ? 'serviceOrder.reception.notReceived' : 'serviceOrder.reception.notHere')}
          </Text>
          {onArrive && (
            <Button variant="default" leftSection={<Car size={16} />} onClick={onArrive}>
              {t('serviceOrder.arrival.title')}
            </Button>
          )}
        </Stack>
      </Paper>
    )
  }

  const dash = '—'
  return (
    <Paper withBorder radius="md" data-testid="reception">
      <Group gap="xs" p="md" style={{ borderBottom: `1px solid ${slate[2]}` }}>
        <Car size={18} />
        <Text fw={600}>{t('serviceOrder.reception.title')}</Text>
      </Group>
      <Stack gap={0} px="md" pb="sm">
        <Row label={t('serviceOrder.reception.received')} testId="reception-received">
          {[
            clockDateTime(stay.arrivedAt, locale),
            stay.arrivedByLabel ?? t('serviceOrder.history.unknownUser'),
            t(`serviceOrder.reception.channel.${stay.arrivalChannel}`),
          ].join(' · ')}
        </Row>
        <Row label={t('serviceOrder.arrival.mileage')} testId="reception-mileage">
          {`${formatNumber(stay.arrivalMileage)} km`}
          {stay.mileageBelowPrevious && stay.previousMileage != null && (
            <Text component="span" size="sm" c="orange" ml="xs">
              {t('serviceOrder.reception.belowPrevious', { km: formatNumber(stay.previousMileage) })}
            </Text>
          )}
        </Row>
        <Row label={t('serviceOrder.arrival.keyTag')}>{stay.keyTag ?? dash}</Row>
        <Row label={t('serviceOrder.arrival.parkingPlace')}>{stay.parkingPlace ?? dash}</Row>
        <Row label={t('serviceOrder.arrival.remark')}>{stay.remark ?? dash}</Row>
        {stay.departedAt && (
          <>
            {/* KAN-817 (criterion 7): the departure as it was stored — how, when, who recorded it, who took the car. */}
            <Row label={t('serviceOrder.departure.left')} testId="departure-left">
              {[
                clockDateTime(stay.departedAt, locale),
                stay.departedByLabel ?? t('serviceOrder.history.unknownUser'),
                stay.departureKind ? t(`serviceOrder.departure.kind.${stay.departureKind}`) : null,
              ]
                .filter(Boolean)
                .join(' · ')}
            </Row>
            <Row label={t('serviceOrder.departure.takenBy')} testId="departure-taken-by">
              {[stay.takenByName, stay.takenByKind && stay.departureKind === 'handover' ? t(`serviceOrder.departure.takerKind.${stay.takenByKind}`) : null]
                .filter(Boolean)
                .join(' · ') || dash}
            </Row>
            {stay.keyHandedOver != null && (
              <Row label={t('serviceOrder.departure.key')}>{stay.keyHandedOver ? t('serviceOrder.departure.yes') : dash}</Row>
            )}
            {stay.departureMileage != null && (
              <Row label={t('serviceOrder.departure.mileage')} testId="departure-mileage">
                {`${formatNumber(stay.departureMileage)} km`}
                {stay.departureMileageBelowPrevious && stay.departurePreviousMileage != null && (
                  <Text component="span" size="sm" c="orange" ml="xs">
                    {t('serviceOrder.reception.belowPrevious', { km: formatNumber(stay.departurePreviousMileage) })}
                  </Text>
                )}
              </Row>
            )}
            {stay.paymentReceived != null && (
              <Row label={t('serviceOrder.departure.paymentReceived')} testId="departure-payment">
                <PaymentRecord
                  payments={stay.payments ?? []}
                  amountUnknown={Boolean(stay.paymentAmountUnknown)}
                  onCorrect={onCorrectPayment}
                />
              </Row>
            )}
          </>
        )}
        <Row label={t('serviceOrder.reception.orders')} testId="reception-orders">
          {stay.orders.map((held, index) => (
            <span key={held.id}>
              {index > 0 && ', '}
              {held.id === order.id ? held.orderNumber : <Link to={serviceOrderHref(held.id)}>{held.orderNumber}</Link>}
            </span>
          ))}
        </Row>
      </Stack>
    </Paper>
  )
}
