import { useId, useState } from 'react'
import { Anchor, Button, Group, Stack, Text, Textarea } from '@mantine/core'
import { ChevronDown, ChevronRight } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { api } from '../../../../api/client'
import type { BillingRead, BillingTakeBack } from '../../../../api/types'
import { useIdempotencyKey } from '../../../../shared/useIdempotencyKey'
import { RefusalAlert } from '../order-detail/RefusalAlert'
import type { OrderBilling } from './useOrderBilling'

/**
 * KAN-964 (ruling 207) — «Rechnungsbereit zurücknehmen», folded away until asked for (KAN-1266) and
 * always with a reason: the order is accepted again, the version stays, marked as taken back; a
 * handover that happened stays. Refused once Finance invoiced the version.
 */
export function TakeBackReady({
  orderId,
  version,
  billing,
  reason,
  onReason,
}: {
  orderId: string
  /** The package's version. */
  version: number
  billing: OrderBilling
  reason: string
  onReason: (reason: string) => void
}) {
  const { t } = useTranslation()
  const idempotency = useIdempotencyKey()
  const [open, setOpen] = useState(false)
  const [asked, setAsked] = useState(false)
  const contentId = useId()
  const Chevron = open ? ChevronDown : ChevronRight
  const missing = reason.trim() === ''
  const error = billing.errorAt('takeBack')

  const takeBack = async () => {
    if (missing) {
      setAsked(true)
      return
    }
    const path = `/service-orders/${orderId}/ready-for-billing/take-back`
    const body: BillingTakeBack = { reason: reason.trim() }
    const done = await billing.write('takeBack', (current) =>
      api.post<BillingRead>(path, body, { 'If-Match': String(current), ...idempotency.headers([path, body, current]) }),
    )
    if (!done) return
    idempotency.renew()
    onReason('')
  }

  return (
    <div>
      <Anchor
        component="button"
        type="button"
        size="sm"
        fw={600}
        aria-expanded={open}
        aria-controls={contentId}
        onClick={() => setOpen(!open)}
        style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }}
        data-testid="billing-take-back"
      >
        <Chevron size={16} aria-hidden="true" />
        {t('serviceOrderBilling.takeBack.button')}
      </Anchor>
      <div id={contentId} hidden={!open}>
        <form
          noValidate
          data-testid="billing-take-back-form"
          onSubmit={(event) => {
            event.preventDefault()
            void takeBack()
          }}
        >
          <Stack gap="sm" mt="sm">
            <Text size="sm">{t('serviceOrderBilling.takeBack.body', { version })}</Text>
            <Textarea
              label={t('serviceOrderBilling.takeBack.reason')}
              required
              error={asked && missing ? t('serviceOrderBilling.takeBack.reasonMissing') : undefined}
              value={reason}
              maxLength={500}
              autosize
              minRows={2}
              onChange={(event) => onReason(event.currentTarget.value)}
            />
            {error !== null && (
              <RefusalAlert error={error} fallbackKey="serviceOrderBilling.takeBack.failed" onReload={() => void billing.reload()} />
            )}
            <Group>
              <Button type="submit" variant="outline" disabled={billing.pending} loading={billing.busy === 'takeBack'}>
                {t('serviceOrderBilling.takeBack.submit')}
              </Button>
            </Group>
          </Stack>
        </form>
      </div>
    </div>
  )
}
