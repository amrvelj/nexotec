import { useEffect, useState } from 'react'
import { Text } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { FormDialog } from '@nexotec/ui-kit'
import { api } from '../../../../api/client'
import type { ServiceOrderRead } from '../../../../api/types'
import { useIdempotencyKey } from '../../../../shared/useIdempotencyKey'
import { useOrderTurns } from '../../orderTurns'
import { RefusalAlert } from './RefusalAlert'

/**
 * KAN-812, criterion 4 — D16 «Nicht erschienen?» (decision 323): the customer
 * did not come. The order stays; its bookings in the planner are released and
 * it waits for a new date. Offered once the drop-off time has passed (check
 * 21); the server refuses it before, said in one sentence.
 */
export function NoShowDialog({
  opened,
  order,
  onClose,
  onSaved,
  onReload,
}: {
  opened: boolean
  order: ServiceOrderRead
  onClose: () => void
  onSaved: (order: ServiceOrderRead) => void
  onReload: () => void
}) {
  const { t } = useTranslation()
  const turns = useOrderTurns()
  const idempotency = useIdempotencyKey()
  const [error, setError] = useState<unknown>(null)
  const [submitting, setSubmitting] = useState(false)

  useEffect(() => {
    if (opened) {
      setError(null)
      idempotency.renew()
    }
  }, [opened, idempotency])

  const submit = async () => {
    setSubmitting(true)
    setError(null)
    try {
      const path = `/service-orders/${order.id}/no-show`
      await turns.takeTurn('noShow', async () => {
        const updated = await api.post<ServiceOrderRead>(path, undefined, {
          'If-Match': String(order.version),
          ...idempotency.headers([path]),
        })
        idempotency.renew()
        onSaved(updated)
      })
    } catch (err) {
      setError(err)
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <FormDialog
      opened={opened}
      onClose={onClose}
      title={t('serviceOrder.noShow.title')}
      onSubmit={submit}
      submitLabel={t('serviceOrder.noShow.submit')}
      cancelLabel={t('common.cancel')}
      submitting={submitting}
      submitDisabled={turns.pending}
    >
      <Text size="sm">{t('serviceOrder.noShow.body')}</Text>
      {error !== null && (
        <RefusalAlert
          error={error}
          fallbackKey="serviceOrder.saveError"
          onReload={() => {
            onReload()
            onClose()
          }}
        />
      )}
    </FormDialog>
  )
}
