import type { BillingAddressRead, OrderPaymentTerms } from '../../../../api/types'

type Translate = (key: string, options?: Record<string, unknown>) => string

export function termsText(t: Translate, code: OrderPaymentTerms | null | undefined, days: number | null | undefined): string {
  if (code) return t(`serviceOrderBilling.terms.codes.${code}`)
  return t('serviceOrderBilling.terms.days', { days: days ?? '—' })
}

/** A postal address on one line, as the package kept it: «Industriestrasse 12, 8304 Wallisellen». */
export function addressLine(address: BillingAddressRead): string {
  const street = [address.street, address.houseNumber].filter(Boolean).join(' ')
  return [street, address.line2, `${address.postalCode} ${address.locality}`].filter(Boolean).join(', ')
}
