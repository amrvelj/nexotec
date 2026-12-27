import { Anchor, Group, Text } from '@mantine/core'
import { Gauge, Phone } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Badge } from '@nexotec/ui-kit'
import type { ServiceOrderRead } from '../../../../api/types'
import { formatKilometres } from '../../../../shared/format'

/**
 * KAN-1334 point 1 — what the service advisor reaches for many times a day, at the top of the
 * order: the customer's phone (a `tel:` link: a usable number only, the mobile first, then the
 * landline, then the work number — `contact.public.contact_phone_to_call`), the car's plate (a
 * known car's current one in the group's register, a car before its VIN its configuration's) and
 * its mileage now. Each is read
 * from the order's read (`contactPhone`, `vehiclePlate`, `vehicleMileage`); an empty one reads
 * «Nicht angegeben», the ruled wording (KAN-923), never a dash.
 */
export function OrderTopFacts({ order }: { order: ServiceOrderRead }) {
  const { t } = useTranslation()
  const notSet = (
    <Text component="span" size="sm" c="dimmed" fs="italic">
      {t('common.notSet')}
    </Text>
  )
  const phone = order.contactPhone ?? null
  return (
    <Group gap="lg" wrap="wrap" role="group" aria-label={t('serviceOrder.top.label')} data-testid="order-top-facts">
      <Group gap={6} wrap="nowrap">
        <Phone size={14} aria-hidden="true" />
        <Text component="span" size="sm" c="dimmed">
          {t('serviceOrder.top.phone')}
        </Text>
        {phone ? (
          <Anchor href={`tel:${phone.replace(/\s+/g, '')}`} size="sm" fw={600} aria-label={t('serviceOrder.top.call', { phone })}>
            {phone}
          </Anchor>
        ) : (
          notSet
        )}
      </Group>
      <Group gap={6} wrap="nowrap">
        <Text component="span" size="sm" c="dimmed">
          {t('serviceOrder.top.plate')}
        </Text>
        {order.vehiclePlate ? <Badge tone="slate">{order.vehiclePlate}</Badge> : notSet}
      </Group>
      <Group gap={6} wrap="nowrap">
        <Gauge size={14} aria-hidden="true" />
        <Text component="span" size="sm" c="dimmed">
          {t('serviceOrder.top.mileage')}
        </Text>
        {order.vehicleMileage != null ? (
          <Text component="span" size="sm" fw={600}>
            {formatKilometres(order.vehicleMileage)}
          </Text>
        ) : (
          notSet
        )}
      </Group>
    </Group>
  )
}
