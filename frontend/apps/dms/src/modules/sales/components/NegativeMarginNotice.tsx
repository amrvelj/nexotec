import { Alert } from '@mantine/core'
import { TriangleAlert } from 'lucide-react'
import { useTranslation } from 'react-i18next'

export interface NegativeMarginNoticeProps {
  /** The deal's figures as the server states them; a withheld or unknown margin is null. */
  deal: { margin?: string | null; discountAmount?: string | null }
}

/**
 * KAN-1328 — a deal below its cost says so in words before its document is generated. A notice,
 * never a block (D-A-18: no policy limits in v1), so the warning colour. It names no figure: cost
 * and margin stay behind the closed disclosure, away from a customer reading along (UI/UX
 * Specification, Progressive disclosure).
 */
export function NegativeMarginNotice({ deal }: NegativeMarginNoticeProps) {
  const { t } = useTranslation()
  if (deal.margin == null) return null
  const margin = Number(deal.margin)
  if (margin >= 0) return null
  const byDiscount = margin + Number(deal.discountAmount ?? 0) >= 0
  return (
    <Alert color="orange" py="xs" role="status" icon={<TriangleAlert size={16} />} data-testid="negative-margin">
      {t(byDiscount ? 'offerWorkspace.pricing.marginNegativeByDiscount' : 'offerWorkspace.pricing.marginNegative')}
    </Alert>
  )
}
