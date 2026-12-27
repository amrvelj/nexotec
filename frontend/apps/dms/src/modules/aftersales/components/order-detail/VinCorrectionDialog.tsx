import { useEffect, useState } from 'react'
import { Group, Stack, Text, TextInput, Textarea } from '@mantine/core'
import { useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Badge, FormDialog } from '@nexotec/ui-kit'
import { ApiError, api } from '../../../../api/client'
import type { ServiceOrderRead, VinCorrectionCreate } from '../../../../api/types'
import { useFieldHint } from '../../../../shared/useFieldHint'
import { useIdempotencyKey } from '../../../../shared/useIdempotencyKey'
import { normalisedVinOrChassisNumber } from '../../../../shared/vin'
import { useOrderTurns } from '../../orderTurns'
import { RefusalAlert } from './RefusalAlert'
import { VinCorrectionOrders } from './VinCorrectionOrders'
import { useVinCorrectionOrders } from './useVinCorrectionOrders'

/** The API's limit on the reason (`VinCorrectionCreate.reason`). */
const REASON_MAX = 500

/** The orders of a further car Vehicle refused the VIN for: the sentence alone would read as this order's. */
function carOfOrderNumbers(error: unknown): string | null {
  const numbers = error instanceof ApiError ? error.details?.carOfOrderNumbers : null
  return Array.isArray(numbers) && numbers.length > 0 ? numbers.map(String).join(', ') : null
}

/**
 * KAN-935 (ruling 234) «VIN korrigieren» on the overview: a VIN entered wrongly on the order is
 * corrected, and the orders, the stay, the planner bookings and the mileages follow to the car with the
 * new VIN (`POST /service-orders/{id}/vin-correction`; If-Match; an Idempotency-Key per opening). The
 * dialog says what moves before it is sent and lists the car's other orders, the list on screen going
 * with the request, as `VinEntryDialog` does; the plate each car was typed with tells the desk whose an
 * order is. The reason is required: it is audited on every order. The server judges the VIN; the dialog
 * only says an empty field, a shape no VIN or chassis number has, or the VIN the car has already.
 */
export function VinCorrectionDialog({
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
  const hint = useFieldHint()
  const queryClient = useQueryClient()
  const [vin, setVin] = useState('')
  const [vinError, setVinError] = useState<string | null>(null)
  const [reason, setReason] = useState('')
  const [reasonError, setReasonError] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<unknown>(null)
  const orders = useVinCorrectionOrders(order, opened)
  // KAN-266: a retried submit replays the first answer instead of a second correction.
  const idempotency = useIdempotencyKey()
  const refusedFor = carOfOrderNumbers(error)

  useEffect(() => {
    if (opened) {
      setVin('')
      setVinError(null)
      setReason('')
      setReasonError(null)
      setError(null)
      idempotency.renew()
    }
  }, [opened, idempotency])

  const submit = async () => {
    const newVin = normalisedVinOrChassisNumber(vin)
    const vinProblem =
      vin.trim() === ''
        ? t('serviceOrder.vinCorrection.missing')
        : newVin === null
          ? t('serviceOrder.vin.invalid')
          : newVin === orders.vin
            ? t('apiRefusal.reasons.vin_unchanged')
            : null
    const reasonProblem = reason.trim() === '' ? t('serviceOrder.vinCorrection.reasonMissing') : null
    setVinError(vinProblem)
    setReasonError(reasonProblem)
    setError(null)
    if (vinProblem || reasonProblem || newVin === null) return
    const { shown } = orders
    if (orders.following === null || shown === null) return // the list is not there yet: nothing is sent unseen
    setSubmitting(true)
    try {
      const path = `/service-orders/${order.id}/vin-correction`
      const body: VinCorrectionCreate = {
        newVin,
        reason: reason.trim(),
        alsoOrderIds: [...orders.following],
        shownOrderIds: shown,
      }
      await turns.takeTurn('vinCorrection', async () => {
        const updated = await api.post<ServiceOrderRead>(path, body, {
          'If-Match': String(order.version),
          ...idempotency.headers([path, body]),
        })
        idempotency.renew()
        // Both records, the configurations and the orders that followed changed too: read again where shown.
        for (const vehicleId of [order.vehicleId, updated.vehicleId]) {
          if (vehicleId) void queryClient.invalidateQueries({ queryKey: ['vehicle-mdm', vehicleId] })
        }
        const typedCars = [order, ...(orders.query.data?.orders ?? [])].map((each) => each.vehicleConfigurationId)
        for (const configurationId of new Set(typedCars)) {
          if (configurationId) void queryClient.invalidateQueries({ queryKey: ['configuration', configurationId] })
        }
        for (const id of shown) void queryClient.invalidateQueries({ queryKey: ['service-order', id] })
        onSaved(updated)
      })
    } catch (err) {
      setError(err)
      // The car's orders changed meanwhile: the list is read again, as proposed, before another try.
      if (err instanceof ApiError && err.details?.reason === 'service_order_vin_orders_changed') {
        orders.reread()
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
      title={t('serviceOrder.vinCorrection.title')}
      onSubmit={submit}
      submitLabel={t('serviceOrder.vinCorrection.submit')}
      cancelLabel={t('common.cancel')}
      submitting={submitting}
      submitDisabled={turns.pending}
      size="lg"
    >
      <Stack gap="md">
        <Text size="sm">{t('serviceOrder.vinCorrection.body')}</Text>
        <Group gap="xs">
          <Text size="sm" c="dimmed">
            {t('serviceOrder.vinCorrection.current')}
          </Text>
          {/* UI/UX Specification, Typography: mono is mandatory for identifiers. */}
          <Text size="sm" ff="monospace" data-testid="vin-correction-current">
            {orders.vin ?? '—'}
          </Text>
          {orders.plate && <Badge tone="slate">{orders.plate}</Badge>}
        </Group>
        <TextInput
          {...hint(t('serviceOrder.vinCorrection.newVin'), t('serviceOrder.vin.fieldHint'))}
          value={vin}
          onChange={(e) => {
            setVin(e.currentTarget.value)
            setVinError(null)
            // The server's refusal was about the VIN that stood here.
            setError(null)
          }}
          maxLength={40}
          required
          data-autofocus
          error={vinError ?? undefined}
          styles={{ input: { fontFamily: 'var(--mantine-font-family-monospace)' } }}
        />
        <Textarea
          label={t('serviceOrder.vinCorrection.reason')}
          value={reason}
          onChange={(e) => {
            setReason(e.currentTarget.value)
            setReasonError(null)
          }}
          error={reasonError ?? undefined}
          maxLength={REASON_MAX}
          autosize
          minRows={2}
          maxRows={5}
          required
        />
        <VinCorrectionOrders
          orders={orders.query.data?.orders}
          loading={orders.query.isLoading}
          failed={orders.query.isError}
          following={orders.following}
          onToggle={orders.toggle}
          onRetry={orders.reread}
        />
        {error !== null && (
          <RefusalAlert
            error={error}
            fallbackKey="serviceOrder.vinCorrection.failed"
            note={refusedFor ? t('serviceOrder.vinCorrection.refusedFor', { orderNumbers: refusedFor }) : undefined}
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
