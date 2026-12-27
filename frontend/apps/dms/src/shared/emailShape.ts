/**
 * KAN-951 / KAN-1180 — the shape an e-mail address must have before a form
 * sends it: something before the @, a domain with a dot after it, no
 * whitespace. A subset of the API's `EmailStr`: what fails here fails there
 * too; a rarer fault is refused by the API and said in the same sentence
 * (`shared/fieldRefusal.ts`). One rule for every form that checks an address
 * before its request (the contact rows, the user invitation).
 */
const EMAIL_SHAPE = /^[^\s@]+@[^\s@.]+(\.[^\s@.]+)+$/

export function isEmailShaped(value: string): boolean {
  return EMAIL_SHAPE.test(value.trim())
}
