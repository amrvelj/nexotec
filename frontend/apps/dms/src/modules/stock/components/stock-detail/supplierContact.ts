import type { ContactRead, ContactRole } from '../../../../api/types'

/** KAN-465: a contact's name as the car page's purchase and the stock read show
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

/** KAN-1262 (ADR-380 (4); Anto, 2026-12-10): only a business is given the
 * supplier role for a purchase; a private seller stays a plain contact, with
 * whatever roles he holds, none included (KAN-1280). The booking refuses a
 * business without it (`supplier_role_missing`). */
export function needsSupplierRole(contact: Pick<ContactRead, 'contactType' | 'roles'>): boolean {
  return contact.contactType === 'business' && !(contact.roles ?? []).includes('supplier')
}

/** KAN-1262: the roles a seller created inside the purchase starts with —
 * «Lieferant» for a business, none for a private person. */
export function sellerRolesForType(contactType: ContactRead['contactType']): ContactRole[] {
  return contactType === 'business' ? ['supplier'] : []
}
