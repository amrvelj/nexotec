import { useEffect, useState } from 'react'
import { Button, Group, SegmentedControl, Stack, Text, Textarea } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { ChfInput, FormDialog } from '@nexotec/ui-kit'
import { api } from '../../../../api/client'
import type { PaymentCorrectionCreate, PaymentMethod, ServiceOrderRead, StayPaymentRead } from '../../../../api/types'
import { figureOf, type NumberEntry } from '../../../../shared/numberEntry'
import { useIdempotencyKey } from '../../../../shared/useIdempotencyKey'
import { toSwissLocale, type SupportedLanguage } from '../../../../i18n'
import { useMissingFields } from '../../../../shared/useMissingFields'
import { formatCurrencyChf } from '../../../../shared/format'
import { clockDateTime } from '../../phone/workshopTime'
import { decimal } from '../../serviceOrderOptions'
import { useOrderTurns } from '../../orderTurns'
import { RefusalAlert } from './RefusalAlert'

export const PAYMENT_METHODS: PaymentMethod[] = ['cash', 'card', 'twint', 'transfer']

/** The amount as the API takes it: a decimal string with two decimals (KAN-827). */
export function paymentAmount(amount: number): string {
  return amount.toFixed(2)
}

/**
 * KAN-1005 (ruling 210, check 52): what the customer paid at the handover — the amount in CHF and
 * how (cash, card, TWINT, transfer). Who took it and when are the signed-in user and now.
 */
export function PaymentFields({
  amount,
  method,
  onAmount,
  onMethod,
  amountError,
}: {
  amount: NumberEntry
  method: PaymentMethod
  onAmount: (amount: NumberEntry) => void
  onMethod: (method: PaymentMethod) => void
  amountError?: string
}) {
  const { t } = useTranslation()
  return (
    <Stack gap="xs">
      <ChfInput
        label={t('serviceOrder.payment.amount')}
        value={amount}
        onChange={onAmount}
        min={0}
        required
        error={amountError}
        data-testid="payment-amount"
      />
      <div>
        <Text size="sm" fw={500} mb={4}>
          {t('serviceOrder.payment.method')}
        </Text>
        <SegmentedControl
          fullWidth
          value={method}
          onChange={(value) => onMethod(value as PaymentMethod)}
          data={PAYMENT_METHODS.map((code) => ({ value: code, label: t(`serviceOrder.payment.methods.${code}`) }))}
          data-testid="payment-method"
        />
      </div>
    </Stack>
  )
}

/** One line of the payment record: amount, how, who took it, when; a correction says why. */
export function PaymentLine({ payment }: { payment: StayPaymentRead }) {
  const { t, i18n } = useTranslation()
  const locale = toSwissLocale(i18n.language as SupportedLanguage)
  const corrected = Boolean(payment.correctedById)
  return (
    <Stack gap={0} align="flex-end" data-testid={`payment-${payment.id}`}>
      <Text size="sm" td={corrected ? 'line-through' : undefined} c={corrected ? 'dimmed' : undefined}>
        {formatCurrencyChf(decimal(payment.amount))} · {t(`serviceOrder.payment.methods.${payment.method}`)}
      </Text>
      <Text size="xs" c="dimmed">
        {t('serviceOrder.payment.takenBy', { name: payment.takenByLabel, when: clockDateTime(payment.takenAt, locale) })}
      </Text>
      {payment.correctionReason && (
        <Text size="xs" c="dimmed">
          {t('serviceOrder.payment.correctionReason', { reason: payment.correctionReason })}
        </Text>
      )}
      {corrected && (
        <Text size="xs" c="dimmed">
          {t('serviceOrder.payment.corrected')}
        </Text>
      )}
    </Stack>
  )
}

/** The payment record of a handover, oldest first, with «Korrigieren» on the latest entry. */
export function PaymentRecord({
  payments,
  amountUnknown,
  onCorrect,
}: {
  payments: StayPaymentRead[]
  amountUnknown: boolean
  /** Omitted when the user may not correct. */
  onCorrect?: (payment: StayPaymentRead) => void
}) {
  const { t } = useTranslation()
  if (amountUnknown) {
    return (
      <Text size="sm" data-testid="payment-amount-unknown">
        {t('serviceOrder.payment.amountUnknown')}
      </Text>
    )
  }
  const latest = payments.find((payment) => !payment.correctedById)
  return (
    <Stack gap="xs" align="flex-end">
      {payments.map((payment) => (
        <PaymentLine key={payment.id} payment={payment} />
      ))}
      {onCorrect && latest && (
        <Group justify="flex-end">
          <Button size="compact-sm" variant="default" onClick={() => onCorrect(latest)} data-testid="payment-correct">
            {t('serviceOrder.payment.correct')}
          </Button>
        </Group>
      )}
    </Stack>
  )
}

/**
 * «Zahlung korrigieren» (KAN-1005, ruling 210): a wrong entry is corrected by a new entry with a
 * reason; the entry itself stays as it was (the database refuses a change, ADR-276).
 */
export function PaymentCorrectionDialog({
  order,
  payment,
  onClose,
  onSaved,
  onReload,
}: {
  order: ServiceOrderRead
  payment: StayPaymentRead | null
  onClose: () => void
  onSaved: (order: ServiceOrderRead) => void
  onReload: () => void
}) {
  const { t } = useTranslation()
  const idempotency = useIdempotencyKey()
  const turns = useOrderTurns()
  const [amountEntry, setAmount] = useState<NumberEntry>('')
  const amount = figureOf(amountEntry)
  const [method, setMethod] = useState<PaymentMethod>('cash')
  const [reason, setReason] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<unknown>(null)
  const missing = useMissingFields({
    amount: amount === '' || amount <= 0 ? t('serviceOrder.payment.amountMissing') : undefined,
    reason: reason.trim() ? undefined : t('serviceOrder.payment.reasonMissing'),
  })

  useEffect(() => {
    if (payment) {
      setAmount(Number(payment.amount))
      setMethod(payment.method)
      setReason('')
      setError(null)
      missing.reset()
    }
  }, [payment, missing.reset])

  const submit = async () => {
    if (!payment || !missing.guard() || amount === '') return
    setSubmitting(true)
    setError(null)
    try {
      const body: PaymentCorrectionCreate = { amount: paymentAmount(amount), method, reason: reason.trim() }
      const path = `/service-orders/${order.id}/handover-payments/${payment.id}/corrections`
      await turns.takeTurn('paymentCorrection', async () => {
        const updated = await api.post<ServiceOrderRead>(path, body, {
          'If-Match': String(order.version),
          ...idempotency.headers([path, body]),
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
      opened={payment !== null}
      onClose={onClose}
      title={t('serviceOrder.payment.correctTitle')}
      onSubmit={submit}
      submitLabel={t('serviceOrder.payment.correctSubmit')}
      cancelLabel={t('common.cancel')}
      submitting={submitting}
      submitDisabled={turns.pending}
    >
      <Stack gap="sm">
        {payment && (
          <Text size="sm" c="dimmed" data-testid="payment-correct-was">
            {t('serviceOrder.payment.was', {
              amount: formatCurrencyChf(decimal(payment.amount)),
              method: t(`serviceOrder.payment.methods.${payment.method}`),
            })}
          </Text>
        )}
        <PaymentFields
          amount={amountEntry}
          method={method}
          onAmount={setAmount}
          onMethod={setMethod}
          amountError={missing.error('amount')}
        />
        <Textarea
          label={t('serviceOrder.payment.reason')}
          value={reason}
          onChange={(e) => setReason(e.currentTarget.value)}
          maxLength={500}
          autosize
          minRows={2}
          required
          error={missing.error('reason')}
        />
        <Text size="sm" c="dimmed">
          {t('serviceOrder.payment.noReceipt')}
        </Text>
        {error !== null && (
          <RefusalAlert
            error={error}
            fallbackKey="serviceOrder.payment.correctError"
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
