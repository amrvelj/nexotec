import { useEffect, useState } from 'react'
import { Alert, Checkbox, Radio, Stack, Text, TextInput } from '@mantine/core'
import { useQuery } from '@tanstack/react-query'
import { Wallet } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { FormDialog } from '@nexotec/ui-kit'
import { api } from '../../../../api/client'
import type { BillingRead, HandoverCreate, PaymentMethod, ServiceOrderRead, TakerKind } from '../../../../api/types'
import { useIdempotencyKey } from '../../../../shared/useIdempotencyKey'
import { toSwissLocale, type SupportedLanguage } from '../../../../i18n'
import { MileageField } from '../../../../shared/MileageField'
import { useMileageCheck } from '../../../../shared/useMileageCheck'
import { useMissingFields } from '../../../../shared/useMissingFields'
import { formatCurrencyChf, formatNumber } from '../../../../shared/format'
import { clockDateTime } from '../../phone/workshopTime'
import { decimal } from '../../serviceOrderOptions'
import type { ChangeTurns } from '../order-closing/useOrderBilling'
import { PaymentFields, paymentAmount } from './HandoverPayment'
import { RefusalAlert } from './RefusalAlert'

function termsText(
  t: (key: string, options?: Record<string, unknown>) => string,
  code: string | null | undefined,
  days: number | null | undefined,
): string {
  if (code) return t(`serviceOrderBilling.terms.codes.${code}`)
  return t('serviceOrderBilling.terms.days', { days: days ?? '—' })
}

/**
 * D12 «Fahrzeug übergeben» (KAN-817; the slice page, table 3.4): the package's total and
 * terms as «Rechnungsbereit» made them, who takes the car — the order's contact («Auftraggeber»), the driver,
 * or another person by name (never a company: the server refuses it and says why) —, the key, the
 * mileage beside the car's last reading (a lower one is taken once confirmed and flagged; a «-» or a
 * decimal is refused at the field — KAN-950, `MileageField`), and with a
 * Kreditsperre the payment: the amount and how it was paid (KAN-1005; ruling 210, check 52 —
 * it replaced the tick «Zahlung erhalten» of ruling 63). Who took it and when are the server's. The car leaves with every
 * order of its stay (check 40); the gate is the server's. With a Kreditsperre and more than one order
 * leaving, the total to pay over all of them and which orders it covers (KAN-1073).
 */
export function HandoverDialog({
  opened,
  order,
  turns,
  onClose,
  onSaved,
  onReload,
}: {
  opened: boolean
  order: ServiceOrderRead
  /** On «Abschluss» the page's changes take turns (KAN-1686); the order page has none. */
  turns?: ChangeTurns
  onClose: () => void
  onSaved: (order: ServiceOrderRead) => void
  onReload: () => void
}) {
  const { t, i18n } = useTranslation()
  const locale = toSwissLocale(i18n.language as SupportedLanguage)
  const idempotency = useIdempotencyKey()
  const [takenBy, setTakenBy] = useState<TakerKind>('contact')
  const [otherName, setOtherName] = useState('')
  const [keyHandedOver, setKeyHandedOver] = useState(false)
  const [mileage, setMileage] = useState('')
  const [paymentAmountValue, setPaymentAmountValue] = useState<number | ''>('')
  const [paymentMethod, setPaymentMethod] = useState<PaymentMethod>('cash')
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<unknown>(null)
  const stay = order.stay
  const needsPayment = Boolean(stay?.handoverNeedsPayment)
  // Criterion 3: a company never takes a car, so it is never offered (the server refuses it too).
  const contactOffered = !stay?.contactIsBusiness
  const driverOffered = Boolean(order.driver) && !stay?.driverIsBusiness
  const firstTaker: TakerKind = contactOffered ? 'contact' : driverOffered ? 'driver' : 'other'
  const missing = useMissingFields({
    otherName: takenBy === 'other' && !otherName.trim() ? t('serviceOrder.handover.otherNameMissing') : undefined,
    mileage: mileage.trim() === '' ? t('serviceOrder.handover.mileageMissing') : undefined,
    // KAN-847: a confirmation tick not set is said beside it, and nothing is sent.
    key: keyHandedOver ? undefined : t('serviceOrder.handover.keyMissing'),
    payment:
      needsPayment && (paymentAmountValue === '' || paymentAmountValue <= 0)
        ? t('serviceOrder.handover.paymentMissing')
        : undefined,
  })

  const billingQuery = useQuery({
    queryKey: ['service-order-billing', order.id, order.version],
    queryFn: () => api.get<BillingRead>(`/service-orders/${order.id}/billing`),
    enabled: opened,
  })
  const pkg = billingQuery.data?.package ?? null
  // KAN-1232: the server's own «last reading» for the handover — the higher of the vehicle's reading
  // and this stay's arrival reading, which reaches the vehicle only by event — so the dialog warns
  // against the value the departure is flagged against.
  const last = stay?.handoverPreviousMileage ?? order.vehicleMileage ?? null
  const mileageCheck = useMileageCheck(mileage, setMileage, last)
  const resetMileageCheck = mileageCheck.reset

  useEffect(() => {
    if (opened) {
      setTakenBy(firstTaker)
      setOtherName('')
      setKeyHandedOver(false)
      setMileage('')
      setPaymentAmountValue('')
      setPaymentMethod('cash')
      setError(null)
      missing.reset()
      resetMileageCheck()
    }
  }, [opened, firstTaker, missing.reset, resetMileageCheck])

  if (!stay) return null
  const pending = turns?.pending ?? false
  const others = stay.orders.filter((held) => held.id !== order.id && held.state !== 'cancelled')

  const submit = async () => {
    // KAN-950: both say what stops them at once — a refused text or a lower value not confirmed
    // is said at the mileage, beside whatever else is missing; nothing is sent.
    const complete = missing.guard()
    const mileageTaken = mileageCheck.guard()
    const km = mileageCheck.km
    if (!complete || !mileageTaken || km === null) return
    setSubmitting(true)
    setError(null)
    const send = async () => {
      const body: HandoverCreate = { takenBy, keyHandedOver, mileage: km }
      if (needsPayment && paymentAmountValue !== '') {
        body.payment = { amount: paymentAmount(paymentAmountValue), method: paymentMethod }
      }
      if (takenBy === 'other') body.takenByName = otherName.trim()
      const path = `/service-orders/${order.id}/handover`
      const updated = await api.post<ServiceOrderRead>(path, body, {
        'If-Match': String(order.version),
        ...idempotency.headers([path, body]),
      })
      idempotency.renew()
      onSaved(updated)
    }
    try {
      await (turns ? turns.takeTurn('handover', send) : send())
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
      title={t('serviceOrder.handover.title')}
      onSubmit={submit}
      submitLabel={t('serviceOrder.handover.submit')}
      cancelLabel={t('common.cancel')}
      submitting={submitting}
      submitDisabled={pending}
      size="lg"
    >
      <Stack gap="sm">
        {order.readyForBillingAt && (
          <Text size="sm" c="dimmed" data-testid="handover-ready-since">
            {t('serviceOrder.handover.readySince', { when: clockDateTime(order.readyForBillingAt, locale) })}
          </Text>
        )}
        {pkg && (
          <Text size="sm" data-testid="handover-package">
            {t('serviceOrder.handover.total')} <b>{formatCurrencyChf(decimal(pkg.roundedTotal))}</b>
            {' · '}
            {t('serviceOrder.handover.paymentTerms')} <b>{termsText(t, pkg.paymentTerms, pkg.paymentTermsDays)}</b>
          </Text>
        )}
        {/* KAN-1073: with a Kreditsperre the payment covers every order that leaves (KAN-1005
            D2 = A); the server counts the total, the same sum its refusal names. */}
        {needsPayment && stay.handoverTotal != null && others.length > 0 && (
          <Text size="sm" data-testid="handover-total-all-orders">
            {t('serviceOrder.handover.totalAllOrders', { orders: stay.orders.filter((held) => held.state !== 'cancelled').map((held) => held.orderNumber).join(', ') })}{' '}
            <b>{formatCurrencyChf(decimal(stay.handoverTotal))}</b>
          </Text>
        )}
        {others.length > 0 && (
          <Text size="sm" data-testid="handover-also-leaving">
            {t('serviceOrder.handover.alsoLeaving', { orders: others.map((held) => held.orderNumber).join(', ') })}
          </Text>
        )}
        <Radio.Group
          label={t('serviceOrder.handover.takenBy')}
          value={takenBy}
          onChange={(value) => setTakenBy(value as TakerKind)}
          required
        >
          <Stack gap={6} mt={6}>
            {contactOffered && (
              <Radio value="contact" label={t('serviceOrder.handover.contact', { name: order.contact.label })} />
            )}
            {driverOffered && order.driver && (
              <Radio value="driver" label={t('serviceOrder.handover.driver', { name: order.driver.label })} />
            )}
            <Radio value="other" label={t('serviceOrder.handover.other')} />
          </Stack>
        </Radio.Group>
        {takenBy === 'other' && (
          <TextInput
            label={t('serviceOrder.handover.otherName')}
            value={otherName}
            onChange={(e) => setOtherName(e.currentTarget.value)}
            maxLength={200}
            required
            error={missing.error('otherName')}
          />
        )}
        <Checkbox
          label={stay.keyTag ? t('serviceOrder.handover.keyWithTag', { tag: stay.keyTag }) : t('serviceOrder.handover.key')}
          checked={keyHandedOver}
          onChange={(e) => setKeyHandedOver(e.currentTarget.checked)}
          error={missing.error('key')}
        />
        <MileageField
          label={t('serviceOrder.handover.mileage')}
          {...mileageCheck.field}
          required
          error={missing.error('mileage')}
        />
        <Text size="sm" c="dimmed" data-testid="handover-last-mileage">
          {last === null ? t('serviceOrder.handover.noLastMileage') : t('serviceOrder.handover.lastMileage', { km: formatNumber(last) })}
        </Text>
        {needsPayment && (
          <Alert color="orange" icon={<Wallet size={18} />} data-testid="handover-credit-block">
            <Stack gap="xs">
              <span>{t('serviceOrder.handover.creditBlock')}</span>
              <PaymentFields
                amount={paymentAmountValue}
                method={paymentMethod}
                onAmount={setPaymentAmountValue}
                onMethod={setPaymentMethod}
                amountError={missing.error('payment')}
              />
              <Text size="xs" c="dimmed">
                {t('serviceOrder.payment.noReceipt')}
              </Text>
            </Stack>
          </Alert>
        )}
        <Text size="sm" c="dimmed">
          {t('serviceOrder.handover.noSignature')}
        </Text>
        {error !== null && (
          <RefusalAlert
            error={error}
            fallbackKey="serviceOrder.handover.error"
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
