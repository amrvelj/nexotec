import type { ContactRead } from '../../../../api/types'

/** KAN-465: a contact's name as the purchase dialog and the stock read show
 * it — the company, else first and last name, else the number (the server's
 * `contact_display_name`, KAN-140). */
export function supplierLabel(contact: Pick<ContactRead, 'companyName' | 'firstName' | 'lastName' | 'contactNumber'>): string {
  return contact.companyName || [contact.firstName, contact.lastName].filter(Boolean).join(' ') || contact.contactNumber
}

/** KAN-465 (PRD-Stock, fiktiver Vorsteuerabzug): whether the supplier is
 * VAT-registered, read from the contact — the rule the booking audits an
 * override against (`app/contact/services/supplier_contact.py`): a confirmed
 * VAT status says it; an unconfirmed «yes» is taken too (KAN-1066, Anto
 * 2026-12-09: it is never a default, and a wrong tick only skips the notional
 * deduction); else an unconfirmed private individual is not registered and an
 * unconfirmed business is unknown (null), so the user decides. */
export function supplierVatPrefill(
  contact: Pick<ContactRead, 'contactType' | 'vatRegistered' | 'vatStatusConfirmed'>,
): boolean | null {
  if (contact.vatStatusConfirmed) return contact.vatRegistered
  if (contact.vatRegistered) return true
  if (contact.contactType === 'individual') return false
  return null
}
