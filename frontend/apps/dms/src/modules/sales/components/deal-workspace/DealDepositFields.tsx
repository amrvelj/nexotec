import { useEffect, useState } from 'react'
import { Group, TextInput } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { ChfInput } from '@nexotec/ui-kit'
import { asFigure, numberFieldError, useDebouncedNumberField } from '../../../../hooks/useDebouncedNumberField'
import { useFieldHint } from '../../../../hooks/useFieldHint'
import type { SalesContractRead } from '../../../../api/types'

interface DealDepositFieldsProps {
  deal: SalesContractRead
  /** The host's autosave PATCH through its save queue; it rejects on a refusal, which the host
   * has already said (KAN-442). */
  patch: (patch: Record<string, unknown>) => Promise<void>
  /** Told while an amount or a day is not saved yet, so «Vertrag bestätigen» waits (KAN-288). */
  onUnsavedChange: (unsaved: boolean) => void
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

function DepositFields({ deal, patch, onUnsavedChange }: DealDepositFieldsProps) {
  const { t } = useTranslation()
  const hint = useFieldHint()
  // The day is saved when the field is left (KAN-1314): a date being typed passes through others.
  // Null while nothing is typed — the field shows the saved day, also again after a refusal.
  const savedDay = deal.depositDueDate ?? ''
  const [dayDraft, setDayDraft] = useState<string | null>(null)
  const [dayLeft, setDayLeft] = useState(false)
  const dayUnsaved = dayDraft !== null && dayDraft !== savedDay

  const save = (changes: Record<string, unknown>, day: string | null) =>
    patch(changes).finally(() => setDayDraft((draft) => (draft === day ? null : draft)))

  const [amount, setAmount, amountUnsaved, amountInvalid, onAmountBlur] = useDebouncedNumberField(
    deal.depositAmount != null ? Number(deal.depositAmount) : null,
    deal.id,
    // CHF 0 is no deposit. A day left without an amount waited for this one, and goes with it.
    (value) => {
      const day = value && dayLeft && dayUnsaved ? dayDraft : null
      return save({ depositAmount: value ? String(value) : null, ...(day ? { depositDueDate: day } : {}) }, day)
    },
    undefined,
    deal.version,
    true
  )
  const figure = asFigure(amount)
  const hasAmount = typeof figure === 'number' && figure > 0

  const leaveDay = (partial: boolean) => {
    setDayLeft(true)
    // A half-typed date reads as empty: that is not the seller taking the day off.
    if (partial || !dayUnsaved) return setDayDraft(null)
    if (dayDraft !== '' && !hasAmount) return
    // An amount still waiting out its debounce goes along: a day alone would be refused.
    const waiting = amountUnsaved && hasAmount ? { depositAmount: String(figure) } : {}
    save({ ...waiting, depositDueDate: dayDraft || null }, dayDraft).catch(() => undefined)
  }

  const unsaved = amountUnsaved || dayUnsaved
  useEffect(() => {
    onUnsavedChange(unsaved)
  }, [unsaved, onUnsavedChange])
  useEffect(() => () => onUnsavedChange(false), [onUnsavedChange])

  return (
    <Group grow align="flex-start" mt="md" data-testid="deal-deposit">
      <ChfInput
        {...hint(t('contractDetail.deposit.amount'), t('contractDetail.deposit.amountHint'))}
        value={amount}
        error={numberFieldError(t, amountInvalid)}
        onChange={setAmount}
        onBlur={onAmountBlur}
      />
      <TextInput
        type="date"
        label={t('contractDetail.deposit.dueDate')}
        value={dayDraft ?? savedDay}
        error={dayLeft && dayUnsaved && dayDraft !== '' && !hasAmount ? t('apiRefusal.reasons.deposit_due_date_without_amount') : undefined}
        onChange={(e) => {
          setDayLeft(false)
          setDayDraft(e.currentTarget.value)
        }}
        onKeyDown={(e) => {
          if (e.key === 'Enter') e.currentTarget.blur()
        }}
        onBlur={(e) => leaveDay(e.currentTarget.validity.badInput)}
      />
    </Group>
  )
}
