import { useRef, useState, type ReactNode } from 'react'
import { Stack, Text } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { FormDialog } from '@nexotec/ui-kit'
import { formatCurrencyChf } from '../../../../shared/format'
import { judgePrice, PLAUSIBLE_CEILING_CHF, PLAUSIBLE_FLOOR_CHF, type PriceReference } from '../../pricePlausibility'

export interface PriceCheck {
  /** The price typed, above zero. */
  price: number
  /** What it is judged against (`priceReference`), or null for the fixed range. */
  reference: PriceReference | null
  /** KAN-920: set when a contract reserves the car — its number, or '' when the projection has not learnt it yet. */
  reservedByContract?: string | null
}

/**
 * KAN-920 (Anto, 2026-12-03, Q1): a price outside the plausible range, or a
 * price change on a car a contract reserves, is asked about — never refused.
 * `check` resolves true at once when there is nothing to ask, else when the
 * dealer confirms; false when they go back. The dialog is `dialog`, rendered
 * by the caller.
 */
export function usePriceConfirmation(): { check: (c: PriceCheck) => Promise<boolean>; dialog: ReactNode } {
  const { t } = useTranslation()
  const [lines, setLines] = useState<string[] | null>(null)
  const resolveRef = useRef<((answer: boolean) => void) | null>(null)

  const check = (c: PriceCheck): Promise<boolean> => {
    const asked: string[] = []
    const verdict = judgePrice(c.price, c.reference)
    if (!verdict.plausible) {
      const price = formatCurrencyChf(c.price)
      asked.push(
        verdict.reference == null
          ? t('stockDetail.priceCheck.outsideRange', {
              price,
              floor: formatCurrencyChf(PLAUSIBLE_FLOOR_CHF),
              ceiling: formatCurrencyChf(PLAUSIBLE_CEILING_CHF),
            })
          : t(`stockDetail.priceCheck.farFrom.${verdict.reference.kind}`, {
              price,
              reference: formatCurrencyChf(verdict.reference.amount),
            }),
      )
    }
    if (c.reservedByContract != null) {
      asked.push(
        c.reservedByContract
          ? t('stockDetail.priceCheck.reservedBy', { contract: c.reservedByContract })
          : t('stockDetail.priceCheck.reservedByUnnamed'),
      )
    }
    if (asked.length === 0) return Promise.resolve(true)
    return new Promise<boolean>((resolve) => {
      resolveRef.current = resolve
      setLines(asked)
    })
  }

  const answer = (confirmed: boolean) => {
    resolveRef.current?.(confirmed)
    resolveRef.current = null
    setLines(null)
  }

  const dialog = (
    <FormDialog
      opened={lines != null}
      onClose={() => answer(false)}
      title={t('stockDetail.priceCheck.title')}
      onSubmit={() => answer(true)}
      submitLabel={t('stockDetail.priceCheck.confirm')}
      cancelLabel={t('stockDetail.priceCheck.back')}
    >
      <Stack gap="xs" data-testid="price-check">
        {(lines ?? []).map((line) => (
          <Text key={line} fz="sm">
            {line}
          </Text>
        ))}
      </Stack>
    </FormDialog>
  )

  return { check, dialog }
}
