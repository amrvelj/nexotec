import { useEffect, useState } from 'react'
import { Stack, TextInput } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { FormDialog } from '@nexotec/ui-kit'
import { ApiError, api } from '../../../../api/client'
import type { ServiceOrderRead, VinEntry } from '../../../../api/types'
import { useFieldHint } from '../../../../shared/useFieldHint'
import { useIdempotencyKey } from '../../../../shared/useIdempotencyKey'
import { normalisedVinOrChassisNumber } from '../../../../shared/vin'
import { useOrderTurns } from '../../orderTurns'
import { PlateQuestion } from './PlateQuestion'
import { RefusalAlert } from './RefusalAlert'
import { VinOtherOrdersChecklist } from './VinOtherOrders'
import { usePlateAnswer } from './usePlateAnswer'
import { useVinOtherOrders } from './useVinOtherOrders'

/**
 * KAN-862 (criterion 3) «VIN eintragen» on the overview: the VIN — or a pre-1981 car's chassis
 * number — finds or creates the car's record, and the order and the other orders of the car the
 * desk leaves ticked point to it (`POST /service-orders/{id}/vin`, If-Match; `alsoOrderIds` always
 * sent, with the list shown as `shownOrderIds`: the server refuses any other list, so no order is told
 * apart unseen — ADR-242 T22). The server judges the number; the dialog only says an empty field or a
 * shape no VIN or chassis number has. KAN-942: a plate that is on another car is asked about here
 * (`PlateQuestion`); the VIN edited, the question is asked afresh.
 */
export function VinEntryDialog({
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
  const { renew: renewKey } = idempotency
  const hint = useFieldHint()
  const [vin, setVin] = useState('')
  const [fieldError, setFieldError] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<unknown>(null)
  const others = useVinOtherOrders(order, opened)
  const plate = usePlateAnswer()
  const resetPlate = plate.reset

  useEffect(() => {
    if (opened) {
      setVin('')
      setFieldError(null)
      setError(null)
      resetPlate()
      renewKey()
    }
  }, [opened, resetPlate, renewKey])

  const submit = async () => {
    setError(null)
    if (vin.trim() === '') {
      setFieldError(t('serviceOrder.vin.missing'))
      return
    }
    const value = normalisedVinOrChassisNumber(vin)
    if (value === null) {
      setFieldError(t('serviceOrder.vin.invalid'))
      return
    }
    if (others.ticked === null || others.shown === null) return // the list is not there yet: nothing is sent unseen
    const answered = plate.request(value)
    if (answered === null) return // the question about the plate is not answered yet
    setSubmitting(true)
    try {
      const body: VinEntry = {
        vin: answered.vin,
        alsoOrderIds: [...others.ticked],
        shownOrderIds: others.shown,
        ...answered.fields,
      }
      await turns.takeTurn('vin', async () => {
        const path = `/service-orders/${order.id}/vin`
        const updated = await api.post<ServiceOrderRead>(path, body, {
          'If-Match': String(order.version),
          ...idempotency.headers([path, body]),
        })
        idempotency.renew()
        onSaved(updated)
      })
    } catch (err) {
      if (plate.take(err)) return
      setError(err)
      // The car's orders changed meanwhile: the list is read again, ticked afresh, before another try.
      if (err instanceof ApiError && err.details?.reason === 'service_order_vin_orders_changed') {
        others.reread()
        onReload()
      }
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <FormDialog
      opened={opened}
      onClose={onClose}
      title={t('serviceOrder.vin.title')}
      onSubmit={submit}
      submitLabel={t('serviceOrder.vin.submit')}
      cancelLabel={t('common.cancel')}
      submitting={submitting}
      submitDisabled={turns.pending}
      size="lg"
    >
      <Stack gap="md">
        <TextInput
          {...hint(t('serviceOrder.vin.field'), t('serviceOrder.vin.fieldHint'))}
          value={vin}
          onChange={(e) => {
            setVin(e.currentTarget.value)
            setFieldError(null)
            // The server's refusal was about the VIN that stood here.
            setError(null)
            plate.reset()
          }}
          maxLength={40}
          required
          data-autofocus
          error={fieldError ?? undefined}
          styles={{ input: { fontFamily: 'var(--mantine-font-family-monospace)' } }}
        />
        <VinOtherOrdersChecklist
          others={others.query.data}
          loading={others.query.isLoading}
          failed={others.query.isError}
          ticked={others.ticked}
          onToggle={others.toggle}
          onRetry={others.reread}
        />
        <PlateQuestion plate={order.vehiclePlate ?? ''} question={plate} />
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
      </Stack>
    </FormDialog>
  )
}
