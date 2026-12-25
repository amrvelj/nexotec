import { useEffect, useState } from 'react'
import { Group } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { ChfInput } from '@nexotec/ui-kit'
import { asFigure, numberFieldError, useDebouncedNumberField } from '../../../../hooks/useDebouncedNumberField'
import { useFieldHint } from '../../../../hooks/useFieldHint'
import { DateField } from '../../../../shared/DateField'
import type { SalesContractRead } from '../../../../api/types'

interface DealDepositFieldsProps {
  deal: SalesContractRead
  /** The host's autosave PATCH through its save queue; it rejects on a refusal, which the host
   * has already said (KAN-442). */
  patch: (patch: Record<string, unknown>) => Promise<void>
  /** Told while an amount or a day is not saved yet, so «Vertrag bestätigen» waits (KAN-288). */
  onUnsavedChange: (unsaved: boolean) => void
  /** Told why an entry here is not saved until the seller changes it, or null. */
  onHeldChange: (reason: string | null) => void
}

/**
 * KAN-1376 (HO-02; H-1, H-1a): the deposit agreed on a pending contract, in its Preisaufbau —
 * «Anzahlung», free up to «Zu bezahlen», and its optional «Zahlbar bis». Not shown where nothing is
 * left to pay. The hint tells it from the leasing's down payment, a field of its own.
 */
export function DealDepositFields(props: DealDepositFieldsProps) {
  const { payable } = props.deal
  return payable != null && Number(payable) > 0 ? <DepositFields {...props} /> : null
}

function DepositFields({ deal, patch, onUnsavedChange, onHeldChange }: DealDepositFieldsProps) {
  const { t } = useTranslation()
  const hint = useFieldHint()
  // The field hands its day over once it is left or picked (`onlyWhenLeft`), and it is saved then. Null
  // while none waits — the field shows the saved day, also again after a refusal.
  const savedDay = deal.depositDueDate ?? ''
  const [dayDraft, setDayDraft] = useState<string | null>(null)
  const dayUnsaved = dayDraft !== null && dayDraft !== savedDay

  const save = (changes: Record<string, unknown>, day: string | null) =>
    patch(changes).finally(() => setDayDraft((draft) => (draft === day ? null : draft)))

  const [amount, setAmount, amountUnsaved, amountInvalid, onAmountBlur] = useDebouncedNumberField(
    deal.depositAmount != null ? Number(deal.depositAmount) : null,
    deal.id,
    // CHF 0 is no deposit. A day entered without an amount waited for this one, and goes with it.
    (value) => {
      const day = value && dayUnsaved ? dayDraft : null
      return save({ depositAmount: value ? String(value) : null, ...(day ? { depositDueDate: day } : {}) }, day)
    },
    undefined,
    deal.version,
    true
  )
  const figure = asFigure(amount)
  const hasAmount = typeof figure === 'number' && figure > 0

  const takeDay = (day: string) => {
    setDayDraft(day === savedDay ? null : day)
    if (day === savedDay || (day !== '' && !hasAmount)) return
    // An amount still waiting out its debounce goes along: a day alone would be refused.
    const waiting = amountUnsaved && hasAmount ? { depositAmount: String(figure) } : {}
    save({ ...waiting, depositDueDate: day || null }, day).catch(() => undefined)
  }

  const unsaved = amountUnsaved || dayUnsaved
  useEffect(() => {
    onUnsavedChange(unsaved)
  }, [unsaved, onUnsavedChange])
  useEffect(() => () => onUnsavedChange(false), [onUnsavedChange])
  const dayWithoutAmount = dayUnsaved && dayDraft !== '' && !hasAmount ? t('apiRefusal.reasons.deposit_due_date_without_amount') : null
  const held = amountInvalid !== null ? t('offerWorkspace.continueDisabled.heldFigure') : dayWithoutAmount
  useEffect(() => {
    onHeldChange(held)
  }, [held, onHeldChange])
  useEffect(() => () => onHeldChange(null), [onHeldChange])

  return (
    <Group grow align="flex-start" mt="md" data-testid="deal-deposit">
      <ChfInput
        {...hint(t('contractDetail.deposit.amount'), t('contractDetail.deposit.amountHint'))}
        value={amount}
        error={numberFieldError(t, amountInvalid)}
        onChange={setAmount}
        onBlur={onAmountBlur}
      />
      <DateField
        label={t('contractDetail.deposit.dueDate')}
        value={dayDraft ?? savedDay}
        error={dayWithoutAmount ?? undefined}
        onChange={takeDay}
        onlyWhenLeft
      />
    </Group>
  )
}
