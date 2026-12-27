import { useEffect, useState } from 'react'
import { SimpleGrid, Stack, Text, TextInput } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { FormDialog } from '@nexotec/ui-kit'
import { ApiError, api } from '../../../../api/client'
import type { ArrivalCreate, ServiceOrderRead } from '../../../../api/types'
import { useFieldHint } from '../../../../shared/useFieldHint'
import { useIdempotencyKey } from '../../../../shared/useIdempotencyKey'
import { MileageField } from '../../../../shared/MileageField'
import { useMileageCheck } from '../../../../shared/useMileageCheck'
import { formatNumber } from '../../../../shared/format'
import { normalisedVinOrChassisNumber } from '../../../../shared/vin'
import { useOrderTurns } from '../../orderTurns'
import { PlateQuestion } from './PlateQuestion'
import { RefusalAlert } from './RefusalAlert'
import { VinOtherOrdersChecklist } from './VinOtherOrders'
import { usePlateAnswer, type PlateAnswerRequest } from './usePlateAnswer'
import { useVinOtherOrders } from './useVinOtherOrders'

/**
 * D14 «Fahrzeug ist da» (KAN-813; the slice page, table 3.4): the mileage
 * (required, a whole number from 0), the key tag, the parking place and a
 * remark, with the car's last reading beside it. A lower mileage than the
 * last is taken once confirmed — Vehicles flags it (check 22); a «-» or a
 * decimal is refused at the field (KAN-950, Anto 2026-12-03: `MileageField`). For a car before its VIN
 * (KAN-862, criterion 3) the VIN that came with the car may be typed too: it
 * is entered first, with the car's other orders the desk leaves ticked
 * (`alsoOrderIds`, with the list shown as `shownOrderIds`, ADR-242 T22), and
 * the car is received on its record; a plate that is on another car is asked
 * about first (KAN-942, `PlateQuestion`). Empty, the car is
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
  const turns = useOrderTurns()
  const hint = useFieldHint()
  const idempotency = useIdempotencyKey()
  const [mileage, setMileage] = useState('')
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
  const plate = usePlateAnswer()
  const resetPlate = plate.reset
  const last = order.vehicleMileage ?? null
  const mileageCheck = useMileageCheck(mileage, (text) => {
    setMileage(text)
    setMissing(false)
    // The field says at once what is wrong with this text; the server's refusal was about the former one.
    setError(null)
  }, last)
  const resetMileageCheck = mileageCheck.reset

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
      resetMileageCheck()
      resetPlate()
    }
  }, [opened, resetMileageCheck, resetPlate])

  const submit = async () => {
    setError(null)
    // A mirror of the server's «a mileage is required»: said at the field, never a held-back button.
    if (mileageCheck.empty) {
      setMissing(true)
      return
    }
    // KAN-950: a refused text or a lower value not confirmed is said at the field; nothing is sent.
    const km = mileageCheck.km
    if (!mileageCheck.guard() || km === null) return
    let answered: PlateAnswerRequest | null = null
    if (asksVin && vin.trim() !== '') {
      const value = normalisedVinOrChassisNumber(vin)
      if (value === null) {
        setVinError(t('serviceOrder.vin.invalid'))
        return
      }
      if (others.ticked === null || others.shown === null) return // the car's other orders are not there yet: nothing is sent unseen
      answered = plate.request(value)
      if (answered === null) return // the question about the plate is not answered yet
    }
    setSubmitting(true)
    try {
      const body: ArrivalCreate = { mileage: km }
      if (keyTag.trim()) body.keyTag = keyTag.trim()
      if (parkingPlace.trim()) body.parkingPlace = parkingPlace.trim()
      if (remark.trim()) body.remark = remark.trim()
      if (answered !== null && others.ticked !== null && others.shown !== null) {
        body.vin = answered.vin
        body.alsoOrderIds = [...others.ticked]
        body.shownOrderIds = others.shown
        Object.assign(body, answered.fields)
      }
      const path = `/service-orders/${order.id}/arrival`
      await turns.takeTurn('arrival', async () => {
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
      submitDisabled={turns.pending}
      size="lg"
    >
      <SimpleGrid cols={{ base: 1, sm: 2 }}>
        <MileageField
          label={t('serviceOrder.arrival.mileage')}
          {...mileageCheck.field}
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
            // The server's refusal was about the VIN that stood here.
            setError(null)
            plate.reset()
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
          <PlateQuestion plate={order.vehiclePlate ?? ''} question={plate} />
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
