import { Anchor, Text } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import type { BillingRead, ServiceOrderRead } from '../../../../api/types'
import { formatCurrencyChf } from '../../../../shared/format'
import { decimal } from '../../serviceOrderOptions'
import { ClosingCard } from './ClosingCard'
import { addressLine, termsText } from './billingText'

/**
 * KAN-1266 — «Rechnung an»: who gets the invoice and where, the payment terms with where they come from
 * (decision 74) and the cost ceiling. Only shown: the order's «Übersicht» changes them (Anto, 24.12.2026).
 */
export function InvoiceToCard({
  number,
  order,
  billing,
  onChangeInOrder,
}: {
  number: number
  order: ServiceOrderRead
  billing: BillingRead
  /** Omitted for a role that may not change them (ADR-104). */
  onChangeInOrder?: () => void
}) {
  const { t } = useTranslation()
  const terms = billing.paymentTerms
  return (
    <ClosingCard part="invoice" number={number} title={t('serviceOrderClosing.invoiceTo.title')} state="done">
      <Text size="sm" data-testid="closing-invoice-recipient">
        {[
          order.invoiceRecipient.label,
          billing.invoiceRecipientAddress ? addressLine(billing.invoiceRecipientAddress) : t('serviceOrderBilling.versions.noAddress'),
        ].join(', ')}
      </Text>
      <Text size="sm" data-testid="billing-terms">
        {t('serviceOrderBilling.terms.label')}: {termsText(t, terms.code, terms.days)} ({t(`serviceOrderBilling.terms.sources.${terms.source}`)})
      </Text>
      <Text size="sm" data-testid="closing-cost-ceiling">
        {billing.costCeiling != null
          ? t('serviceOrderClosing.invoiceTo.costCeiling', { amount: formatCurrencyChf(decimal(billing.costCeiling)) })
          : t('serviceOrderClosing.invoiceTo.noCostCeiling')}
      </Text>
      {onChangeInOrder && (
        <Anchor component="button" type="button" size="sm" fw={600} style={{ alignSelf: 'flex-start' }} onClick={onChangeInOrder}>
          {t('serviceOrderClosing.changeInOrder')}
        </Anchor>
      )}
    </ClosingCard>
  )
}
