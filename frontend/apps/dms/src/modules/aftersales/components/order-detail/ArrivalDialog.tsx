import { useEffect, useState } from 'react'
import { NumberInput, SimpleGrid, Stack, Text, TextInput } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { FormDialog } from '@nexotec/ui-kit'
import { ApiError, api } from '../../../../api/client'
import type { ArrivalCreate, ServiceOrderRead } from '../../../../api/types'
import { useFieldHint } from '../../../../hooks/useFieldHint'
import { useIdempotencyKey } from '../../../../hooks/useIdempotencyKey'
import { formatNumber } from '../../../../utils/format'
import { normalisedVinOrChassisNumber } from '../../../../utils/vin'
import { RefusalAlert } from './RefusalAlert'
import { VinOtherOrdersChecklist } from './VinOtherOrders'
import { useVinOtherOrders } from './useVinOtherOrders'

/**
 * D14 «Fahrzeug ist da» (KAN-813; the slice page, table 3.4): the mileage
 * (required, a whole number from 0), the key tag, the parking place and a
 * remark, with the car's last reading beside it. A lower mileage than the
 * last is taken — Vehicles flags it (check 22). For a car before its VIN
 * (KAN-862, criterion 3) the VIN that came with the car may be typed too: it
 * is entered first, with the car's other orders the desk leaves ticked
 * (`alsoOrderIds`, with the list shown as `shownOrderIds`, ADR-242 T22), and
 * the car is received on its record. Empty, the car is
 * received without it and stays «VIN fehlt».
 */
export function ArrivalDialog({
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
  const hint = useFieldHint()
  const idempotency = useIdempotencyKey()
  const [mileage, setMileage] = useState<number | ''>('')
  const [vin, setVin] = useState('')
  const [vinError, setVinError] = useState<string | null>(null)
  const [keyTag, setKeyTag] = useState('')
  const [parkingPlace, setParkingPlace] = useState('')
  const [remark, setRemark] = useState('')
  const [missing, setMissing] = useState(false)
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<unknown>(null)
  const asksVin = order.vinMissing === true
  const others = useVinOtherOrders(order, opened && asksVin)

  useEffect(() => {
    if (opened) {
      setMileage('')
      setVin('')
      setVinError(null)
      setKeyTag('')
      setParkingPlace('')
      setRemark('')
      setMissing(false)
      setError(null)
    }
  }, [opened])

  const last = order.vehicleMileage ?? null
  const below = typeof mileage === 'number' && last !== null && mileage < last

  const submit = async () => {
    // A mirror of the server's «a mileage is required»: said at the field, never a held-back button.
    if (mileage === '') {
      setMissing(true)
      return
    }
    let value: string | null = null
    if (asksVin && vin.trim() !== '') {
      value = normalisedVinOrChassisNumber(vin)
      if (value === null) {
        setVinError(t('serviceOrder.vin.invalid'))
        return
      }
      if (others.ticked === null || others.shown === null) return // the car's other orders are not there yet: nothing is sent unseen
    }
    setSubmitting(true)
    setError(null)
    try {
      const body: ArrivalCreate = { mileage }
      if (keyTag.trim()) body.keyTag = keyTag.trim()
      if (parkingPlace.trim()) body.parkingPlace = parkingPlace.trim()
      if (remark.trim()) body.remark = remark.trim()
      if (value !== null && others.ticked !== null && others.shown !== null) {
        body.vin = value
        body.alsoOrderIds = [...others.ticked]
        body.shownOrderIds = others.shown
      }
      const path = `/service-orders/${order.id}/arrival`
      const updated = await api.post<ServiceOrderRead>(path, body, {
        'If-Match': String(order.version),
        ...idempotency.headers([path, body]),
      })
      idempotency.renew()
      onSaved(updated)
    } catch (err) {
      setError(err)
      // The car's orders changed meanwhile: the list is read again, ticked afresh, before another try.
      if (err instanceof ApiError && err.details?.reason === 'service_order_vin_orders_changed') {
        others.reread()
      }
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <FormDialog
      opened={opened}
      onClose={onClose}
      title={t('serviceOrder.arrival.title')}
      onSubmit={submit}
      submitLabel={t('serviceOrder.arrival.submit')}
      cancelLabel={t('common.cancel')}
      submitting={submitting}
      size="lg"
    >
      <SimpleGrid cols={{ base: 1, sm: 2 }}>
        <NumberInput
          label={t('serviceOrder.arrival.mileage')}
          value={mileage}
          onChange={(value) => {
            setMileage(typeof value === 'number' ? value : value === '' ? '' : Number(value))
            setMissing(false)
          }}
          min={0}
          max={9_999_999}
          clampBehavior="strict"
          allowNegative={false}
          allowDecimal={false}
          thousandSeparator="'"
          suffix=" km"
          required
          data-autofocus
          error={missing ? t('serviceOrder.arrival.mileageMissing') : undefined}
        />
        <TextInput
          label={t('serviceOrder.arrival.keyTag')}
          value={keyTag}
          onChange={(e) => setKeyTag(e.currentTarget.value)}
          maxLength={50}
        />
        <TextInput
          label={t('serviceOrder.arrival.parkingPlace')}
          value={parkingPlace}
          onChange={(e) => setParkingPlace(e.currentTarget.value)}
          maxLength={100}
        />
      </SimpleGrid>
      {asksVin && (
        <TextInput
          mt="sm"
          {...hint(t('serviceOrder.vin.arrivalField'), t('serviceOrder.vin.arrivalFieldHint'))}
          value={vin}
          onChange={(e) => {
            setVin(e.currentTarget.value)
            setVinError(null)
          }}
          maxLength={40}
          error={vinError ?? undefined}
          styles={{ input: { fontFamily: 'var(--mantine-font-family-monospace)' } }}
          data-testid="arrival-vin"
        />
      )}
      {asksVin && vin.trim() !== '' && (
        <Stack mt="sm">
          <VinOtherOrdersChecklist
            others={others.query.data}
            loading={others.query.isLoading}
            failed={others.query.isError}
            ticked={others.ticked}
            onToggle={others.toggle}
            onRetry={others.reread}
          />
        </Stack>
      )}
      <TextInput
        mt="sm"
        label={t('serviceOrder.arrival.remark')}
        value={remark}
        onChange={(e) => setRemark(e.currentTarget.value)}
        maxLength={1000}
      />
      <Text size="sm" c="dimmed" mt="sm" data-testid="arrival-last-mileage">
        {last === null ? t('serviceOrder.arrival.noLastMileage') : t('serviceOrder.arrival.lastMileage', { km: formatNumber(last) })}
      </Text>
      {below && (
        <Text size="sm" c="orange" data-testid="arrival-below-last">
          {t('serviceOrder.arrival.belowLast')}
        </Text>
      )}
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
