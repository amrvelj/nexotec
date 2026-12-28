import { useEffect, useRef, useState } from 'react'
import { Group } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { ChfInput, EmptyFieldLabel, KeyValueRow } from '@nexotec/ui-kit'
import { asFigure } from '../../../../shared/numberEntry'
import { numberFieldError, useDebouncedNumberField } from '../../../../shared/useDebouncedNumberField'
import { useFieldHint } from '../../../../shared/useFieldHint'
import { DateField } from '../../../../shared/DateField'
import { formatCurrencyChf, formatDateOnly } from '../../../../shared/format'
import { toSwissLocale, type SupportedLanguage } from '../../../../i18n'
import type { SalesContractRead } from '../../../../api/types'
import { depositRefusalText, isDayWithoutAmount, isOverDepositAmount } from '../../depositRefusal'

interface DealDepositFieldsProps {
  deal: SalesContractRead
  /** The host's autosave PATCH through its save queue; it rejects on a refusal. The host has said
   * it already (KAN-442), except one over the deposit itself, which is said here. */
  patch: (patch: Record<string, unknown>) => Promise<void>
  /** Told while an amount or a day is not saved yet, so «Vertrag bestätigen» waits (KAN-288). */
  onUnsavedChange: (unsaved: boolean) => void
  /** Told why an entry here is not saved until the seller changes it, or null. */
  onHeldChange: (reason: string | null) => void
  /** KAN-1649 (ADR-104): without the right to write the contract the two are text. */
  canWrite?: boolean
}

/**
 * KAN-1376 (HO-02; H-1, H-1a): the deposit agreed on a pending contract, in its Preisaufbau —
 * «Anzahlung», free up to «Zu bezahlen», and its optional «Zahlbar bis». Not shown where nothing is
 * left to pay. The hint tells it from the leasing's down payment, a field of its own.
 */
export function DealDepositFields({ canWrite = true, ...props }: DealDepositFieldsProps) {
  const { payable } = props.deal
  if (payable == null || Number(payable) <= 0) return null
  return canWrite ? <DepositFields key={props.deal.id} {...props} /> : <DepositFigures deal={props.deal} />
}

function DepositFigures({ deal }: Pick<DealDepositFieldsProps, 'deal'>) {
  const { t, i18n } = useTranslation()
  const hint = useFieldHint()
  const notSet = <EmptyFieldLabel>{t('common.notSet')}</EmptyFieldLabel>
  return (
    <div data-testid="deal-deposit">
      <KeyValueRow label={hint(t('contractDetail.deposit.amount'), t('contractDetail.deposit.amountHint')).label}>
        {deal.depositAmount != null ? formatCurrencyChf(Number(deal.depositAmount)) : notSet}
      </KeyValueRow>
      <KeyValueRow label={t('contractDetail.deposit.dueDate')}>
        {deal.depositDueDate ? formatDateOnly(deal.depositDueDate, toSwissLocale(i18n.language as SupportedLanguage)) : notSet}
      </KeyValueRow>
    </div>
  )
}

/** A due day entered and not saved: it waits for an amount, is on its way, or was refused. */
type EnteredDay = { value: string; waits: boolean; error?: string }
/** An amount the server refused, kept as typed: over itself, or over the due day saved beside it. */
type RefusedAmount = { figure: number; error?: string; dayError?: string }

function DepositFields({ deal, patch, onUnsavedChange, onHeldChange }: Omit<DealDepositFieldsProps, 'canWrite'>) {
  const { t } = useTranslation()
  const hint = useFieldHint()
  // The field hands its day over once it is left or picked (`onlyWhenLeft`), and it is saved then.
  const savedDay = deal.depositDueDate ?? ''
  const [day, setDay] = useState<EnteredDay | null>(null)
  // The autosaving field goes back to the saved figure when a save is refused; one refused over the
  // deposit stays in front of the seller instead, with its reason, and is not sent again by itself.
  const [refused, setRefused] = useState<RefusedAmount | null>(null)
  const typedAmount = useRef<number | ''>('')

  const save = async (changes: { depositAmount?: string | null; depositDueDate?: string | null }): Promise<void> => {
    const sentDay = changes.depositDueDate === undefined ? null : (changes.depositDueDate ?? '')
    if (sentDay !== null) setDay({ value: sentDay, waits: false })
    // A day entered since this one was sent stays as it is.
    const settleDay = (next: EnteredDay | null) => setDay((now) => (now && !now.waits && now.value === sentDay ? next : now))
    try {
      await patch(changes)
      settleDay(null)
      if (changes.depositAmount !== undefined) setRefused(null)
    } catch (err) {
      const error = depositRefusalText(t, err)
      const figure = changes.depositAmount ? Number(changes.depositAmount) : null
      if (error === null) {
        settleDay(null)
        setRefused(null)
      } else if (isOverDepositAmount(err)) {
        settleDay(sentDay ? { value: sentDay, waits: true } : null)
        if (figure !== null && typedAmount.current === figure) setRefused({ figure, error })
      } else if (sentDay) {
        // Entered while its amount was being saved, and that one was refused: it waits for the next.
        settleDay(isDayWithoutAmount(err) ? { value: sentDay, waits: true } : { value: sentDay, waits: false, error })
        // The amount was not what was refused: it is saved without the day.
        if (figure !== null) return save({ depositAmount: changes.depositAmount })
      } else if (figure !== null && typedAmount.current === figure) {
        setRefused({ figure, dayError: error })
      }
      throw err
    }
  }

  const [entered, setEntered, amountUnsaved, amountInvalid, onAmountBlur] = useDebouncedNumberField(
    deal.depositAmount != null ? Number(deal.depositAmount) : null,
    deal.id,
    // CHF 0 is no deposit. A day entered without an amount waited for this one, and goes with it.
    (value) => save({ depositAmount: value ? String(value) : null, ...(value && day?.waits ? { depositDueDate: day.value } : {}) }),
    undefined,
    deal.version,
    true
  )
  const amount = refused?.figure ?? entered
  const figure = asFigure(amount)
  typedAmount.current = figure
  const hasAmount = typeof figure === 'number' && figure > 0 && refused?.error === undefined

  const takeDay = (value: string) => {
    if (value === savedDay) {
      setDay(null)
      return
    }
    if (value !== '' && !hasAmount) {
      setDay({ value, waits: true })
      return
    }
    // An amount not saved yet goes along: a day alone would be refused.
    const waiting = (amountUnsaved || refused !== null) && hasAmount ? { depositAmount: String(figure) } : {}
    if (refused !== null && hasAmount) setRefused({ figure: refused.figure })
    save({ ...waiting, depositDueDate: value || null }).catch(() => undefined)
  }

  // A day that waited goes alone once the amount is the saved one: no save of the amount takes it along.
  const goesAlone = day?.waits === true && hasAmount && refused === null && Number(deal.depositAmount) === figure
  useEffect(() => {
    if (goesAlone && day) save({ depositDueDate: day.value }).catch(() => undefined)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [goesAlone])

  // Refused over «Zu bezahlen», which is another one now: the amount is judged again.
  useEffect(() => {
    if (refused?.error === undefined) return
    setRefused(null)
    setEntered(refused.figure)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [deal.payable])

  const unsaved = amountUnsaved || refused !== null || (day !== null && day.value !== savedDay)
  useEffect(() => {
    onUnsavedChange(unsaved)
  }, [unsaved, onUnsavedChange])
  useEffect(() => () => onUnsavedChange(false), [onUnsavedChange])
  const dayError =
    day?.error ?? refused?.dayError ?? (day?.waits && !hasAmount && !refused ? t('apiRefusal.reasons.deposit_due_date_without_amount') : null)
  const held = amountInvalid !== null ? t('offerWorkspace.continueDisabled.heldFigure') : (refused?.error ?? dayError)
  useEffect(() => {
    onHeldChange(held)
  }, [held, onHeldChange])
  useEffect(() => () => onHeldChange(null), [onHeldChange])

  return (
    <Group grow align="flex-start" mt="md" data-testid="deal-deposit">
      <ChfInput
        {...hint(t('contractDetail.deposit.amount'), t('contractDetail.deposit.amountHint'))}
        value={amount}
        error={numberFieldError(t, amountInvalid) ?? refused?.error}
        onChange={(value) => {
          setRefused(null)
          setEntered(value)
        }}
        onBlur={onAmountBlur}
      />
      <DateField
        label={t('contractDetail.deposit.dueDate')}
        value={day?.value ?? savedDay}
        error={dayError ?? undefined}
        onChange={takeDay}
        onlyWhenLeft
      />
    </Group>
  )
}
