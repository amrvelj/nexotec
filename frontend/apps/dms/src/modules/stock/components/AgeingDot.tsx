import { semantic } from '@nexotec/ui-kit'
import { useTranslation } from 'react-i18next'
import type { StockItemRead } from '../../../api/types'

/** The ageing colour of a stock car (PRD-Stock FR-I-14): one dot, green, amber or red, named
 * by its bucket in the UI language for a screen reader. The grid's «Standtage-Ampel» column
 * and the stock detail's «Standtage» (KAN-1055) both render it. */
export function AgeingDot({ bucket }: { bucket: NonNullable<StockItemRead['ageingBucket']> }) {
  const { t } = useTranslation()
  return (
    <span
      role="img"
      aria-label={t(`stockEnums.ageingBucket.${bucket}`)}
      data-testid="ageing-dot"
      data-bucket={bucket}
      style={{
        display: 'inline-block',
        width: 10,
        height: 10,
        borderRadius: '50%',
        backgroundColor:
          bucket === 'green' ? semantic.success.text : bucket === 'amber' ? semantic.warning.text : semantic.destructive.text,
      }}
    />
  )
}
