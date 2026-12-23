import type { TFunction } from 'i18next'
import { ApiError } from '../api/client'
import { apiRefusalText, refusedField } from './apiRefusal'

/**
 * KAN-951 — a schema 422 names the field it refused (`details.errors[].loc`,
 * the camelCase body field). For a field whose format is the whole rule, the
 * screen says which field and the format it expects (UI/UX Specification,
 * Forms: every error says how to fix it), never the general «Einige Angaben
 * sind ungültig». The API's own English `msg` is never shown.
 *
 * The same sentence is said by a create form that checks a value before it
 * reaches the API (`fieldFormatText`), so one field has one wording.
 */
const FIELD_FORMAT_KEYS: Record<string, string> = {
  iban: 'apiRefusal.fields.iban',
  emailAddress: 'apiRefusal.fields.emailAddress',
  phoneE164: 'apiRefusal.fields.phoneE164',
  // KAN-1313: nine digits, typed with or without the dots of the Fahrzeugausweis.
  stammnummer: 'apiRefusal.fields.stammnummer',
}

export type FormatField = 'iban' | 'emailAddress' | 'phoneE164' | 'stammnummer'

/** The sentence for a field whose value has the wrong format. */
export function fieldFormatText(t: TFunction, field: FormatField): string {
  return t(FIELD_FORMAT_KEYS[field])
}

/** The field-naming sentence for a schema 422 on a known field, else null. */
export function fieldRefusalText(t: TFunction, err: unknown): string | null {
  if (!(err instanceof ApiError) || err.status !== 422) return null
  const field = refusedField(err)
  if (!field || !Object.prototype.hasOwnProperty.call(FIELD_FORMAT_KEYS, field)) return null
  return t(FIELD_FORMAT_KEYS[field])
}

/** `apiRefusalText`, with a schema 422 on a known field said by its field. */
export function refusalText(t: TFunction, err: unknown, fallbackKey: string): string {
  return fieldRefusalText(t, err) ?? apiRefusalText(t, err, fallbackKey)
}
