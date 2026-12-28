import { useEffect, useRef, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { Alert, Button, Divider, Group, Stack, Text } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { Badge, ChfInput, focusRefusedEntry } from '@nexotec/ui-kit'
import { ApiError } from '../../../../api/client'
import type { SalesContractHandoverRead, SalesContractRead } from '../../../../api/types'
import { asFigure } from '../../../../shared/numberEntry'
import { useFieldHint } from '../../../../shared/useFieldHint'
import { DateField } from '../../../../shared/DateField'
import { useMissingFields } from '../../../../shared/useMissingFields'
import { useTypedEntries } from '../../../../shared/typedEntries'
import { apiRefusalText } from '../../../../shared/apiRefusal'
import { formatCurrencyChf, formatDate, formatDateOnly } from '../../../../shared/format'
import { toSwissLocale, type SupportedLanguage } from '../../../../i18n'

/** One write of the handover: its path below the contract, and what it says. */
export type PutHandover = (path: 'handover' | 'handover/deposit', body: object) => Promise<unknown>

export interface HandoverDepositProps {
  /** The signed contract: its own deposit, frozen, and «Zu bezahlen», which limits what is asked for. */
  contract: SalesContractRead
  /** What is asked for now, read with the region. */
  handover: SalesContractHandoverRead
  /** The region's query, read again after a refused save. */
  queryKey: readonly unknown[]
  /** Saves through the region's queue, which holds the handover's version. */
  put: PutHandover
  canWrite: boolean
}

/**
 * KAN-1376 (HO-02; H-1b, H-4): the deposit in the region «Übergabe» — what is asked for and until
 * when, marked once that day has passed. After signing the seller sets or raises it
 * (`PUT …/handover/deposit`, the handover's `If-Match`); the signed figure stays beside it. Nothing
 * waits for it, and no payment is recorded here (ADR-408 (3)).
 */
export function HandoverDeposit({ contract, handover, queryKey, put, canWrite }: HandoverDepositProps) {
  const { t, i18n } = useTranslation()
  const locale = toSwissLocale(i18n.language as SupportedLanguage)
  const hint = useFieldHint()
  const queryClient = useQueryClient()
  const savedAmount = handover.depositAmount != null ? Number(handover.depositAmount) : ''
  const savedDay = handover.depositDueDate ?? ''
  const [amount, setAmount] = useState<number | string>(savedAmount)
  const [day, setDay] = useState(savedDay)
  const [saving, setSaving] = useState(false)
  const [noChanges, setNoChanges] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const fieldsRef = useRef<HTMLDivElement>(null)
  useEffect(() => {
    setAmount(savedAmount)
    setDay(savedDay)
  }, [savedAmount, savedDay])

  const figure = asFigure(amount)
  const missing = useMissingFields({
    amount: typeof figure === 'number' && figure > 0 ? undefined : t('contractDetail.deposit.amountMissing'),
  })
  const dirty = figure !== savedAmount || day !== savedDay
  useTypedEntries(dirty)

  // A reader «ohne Preise» gets no amount, and is told that one is agreed and until when (ADR-348).
  const hasPayable = contract.payable != null && Number(contract.payable) > 0
  const isAgreed = handover.depositAgreed
  if (!hasPayable && !isAgreed) return null

  const save = async () => {
    setNoChanges(false)
    if (focusRefusedEntry(fieldsRef.current) || !missing.guard()) return
    if (!dirty) return setNoChanges(true)
    setSaving(true)
    setError(null)
    try {
      await put('handover/deposit', { depositAmount: String(figure), depositDueDate: day || null })
    } catch (err) {
      setError(apiRefusalText(t, err, 'contractDetail.deposit.saveFailed'))
      if (err instanceof ApiError && err.status === 409) void queryClient.invalidateQueries({ queryKey })
    } finally {
      setSaving(false)
    }
  }

  // «{{prefix}}» or «{{prefix}}Due», with the amount and the day it is due.
  const line = (key: string, value: string | null | undefined, due: string | null | undefined) =>
    t(`contractDetail.deposit.${key}${due ? 'Due' : ''}`, {
      amount: value != null ? formatCurrencyChf(value) : '',
      date: due ? formatDateOnly(due, locale) : '',
    })

  return (
    <Stack gap="xs" mt="md" data-testid="handover-deposit">
      <Divider />
      <Group gap="xs">
        <Text>
          {isAgreed
            ? line(handover.depositAmount != null ? 'summary' : 'withheld', handover.depositAmount, handover.depositDueDate)
            : t('contractDetail.deposit.none')}
        </Text>
        {handover.depositOverdue && <Badge tone="warning">{t('contractDetail.deposit.overdue')}</Badge>}
      </Group>
      {handover.depositAgreedAt && (
        <Text size="sm" c="dimmed">
          {t(handover.depositAgreedByLabel ? 'contractDetail.deposit.agreedAfterBy' : 'contractDetail.deposit.agreedAfter', {
            date: formatDate(handover.depositAgreedAt, locale),
            name: handover.depositAgreedByLabel ?? '',
          })}
        </Text>
      )}
      {handover.depositAgreedAt && contract.depositAmount != null && (
        <Text size="sm" c="dimmed">
          {line('signed', contract.depositAmount, contract.depositDueDate)}
        </Text>
      )}
      {canWrite && hasPayable && (
        <Group ref={fieldsRef} align="flex-start" gap="md">
          <ChfInput
            {...hint(t('contractDetail.deposit.amount'), t('contractDetail.deposit.amountHint'))}
            value={amount}
            error={missing.error('amount')}
            onChange={(value) => {
              setNoChanges(false)
              setAmount(value)
            }}
          />
          <DateField
            label={t('contractDetail.deposit.dueDate')}
            value={day}
            onChange={(next) => {
              setNoChanges(false)
              setDay(next)
            }}
          />
        </Group>
      )}
      {error && (
        <Alert color="red" role="alert" withCloseButton closeButtonLabel={t('common.dismiss')} onClose={() => setError(null)}>
          {error}
        </Alert>
      )}
      {canWrite && hasPayable && (
        <Group justify="flex-end" gap="sm">
          {noChanges && (
            <Text c="dimmed" fz="sm" role="status">
              {t('common.noChanges')}
            </Text>
          )}
          <Button variant="default" onClick={() => void save()} loading={saving}>
            {t('contractDetail.deposit.agree')}
          </Button>
        </Group>
      )}
    </Stack>
  )
}
