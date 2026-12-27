import { useCallback, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { PasteRefusalText, type PasteRefusal } from '@nexotec/ui-kit'

/**
 * KAN-1718 — why a number field did not take a pasted text, in the UI language. Mounted once above the
 * app (`main.tsx`; `test/renderWithProviders.tsx` as the app mounts it), because the kit's
 * `NumberInput` and `ChfInput` ship no string.
 */
export function PasteRefusals({ children }: { children: ReactNode }) {
  const { t } = useTranslation()
  const say = useCallback(
    (refusal: PasteRefusal) => {
      switch (refusal.reason) {
        case 'twoReadings':
          return t('common.paste.twoReadings', { text: refusal.text, asDecimal: refusal.asDecimal, asThousands: refusal.asThousands })
        case 'noFigure':
          return t('common.paste.noFigure')
        case 'negative':
          return t('common.notNegative')
        case 'fraction':
          return t('common.wholeNumber')
      }
    },
    [t],
  )
  return <PasteRefusalText say={say}>{children}</PasteRefusalText>
}
