import type { FormatField } from '../../utils/fieldRefusal'

/**
 * KAN-951 — the format a phone row and an e-mail row must have, checked
 * where no request is made yet: the create dialog holds its rows in memory
 * until «Kontakt erstellen», so «keine-email» was taken as a saved row and
 * refused only by the whole form's 422. The API stays the authority (a row
 * on Contact 360 is checked by its own POST/PATCH, and the create POST
 * still validates every row); this only says it earlier, in the row.
 *
 * The phone rule IS the API's (`_E164_RE` in app/core/validators.py —
 * `tests/test_kan951_e164_rule_shared.py` holds the two equal).
 * The e-mail rule is a subset of the API's `EmailStr`: what fails here
 * fails there too; a rarer fault is refused by the API, said in the same
 * sentence (`utils/fieldRefusal.ts`).
 */
export const E164_PATTERN = /^\+[1-9]\d{6,14}$/

// Something before the @, a domain with a dot after it, no whitespace.
const EMAIL_SHAPE = /^[^\s@]+@[^\s@.]+(\.[^\s@.]+)+$/

export type ContactPointKind = 'phone' | 'email'

/** The field whose format `value` misses, or null when it has it. */
export function contactPointFormatFault(kind: ContactPointKind, value: string): FormatField | null {
  const trimmed = value.trim()
  if (kind === 'phone') return E164_PATTERN.test(trimmed) ? null : 'phoneE164'
  return EMAIL_SHAPE.test(trimmed) ? null : 'emailAddress'
}

/** A value a row refuses, carrying the field it names (said by `fieldFormatText`). */
export class ContactPointFormatError extends Error {
  readonly field: FormatField

  constructor(field: FormatField) {
    super(field)
    this.field = field
  }
}
