import { useCallback, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { NumberRefusalText, type NumberRefusal } from '@nexotec/ui-kit'

/**
 * KAN-1718, KAN-1714 — why a number field did not take a pasted text, or refuses a figure outside its
 * bounds, which the sentence names, in the UI language. Mounted once above the
 * app (`main.tsx`; `test/renderWithProviders.tsx` as the app mounts it), because the kit's
 * `NumberInput` and `ChfInput` ship no string.
 */
export function NumberRefusals({ children }: { children: ReactNode }) {
  const { t } = useTranslation()
  const say = useCallback(
    (refusal: NumberRefusal) => {
      switch (refusal.reason) {
        case 'twoReadings':
          return t('common.paste.twoReadings', { text: refusal.text, asDecimal: refusal.asDecimal, asThousands: refusal.asThousands })
        case 'noFigure':
          return t('common.paste.noFigure')
        case 'fraction':
          return t('common.wholeNumber')
        case 'tooFine':
          return t('common.paste.tooFine', { count: refusal.most })
        case 'outside': {
          const { min, max } = refusal
          if (min === undefined) return t('common.notAbove', { limit: max })
          return max === undefined ? t('common.notBelow', { limit: min }) : t('common.notBetween', { lowest: min, highest: max })
        }
      }
    },
    [t],
  )
  return <NumberRefusalText say={say}>{children}</NumberRefusalText>
}
