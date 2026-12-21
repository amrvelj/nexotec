import type { TFunction } from 'i18next'

// The marketplace fields the API names a blocking condition by
// (inventory/services/listing_conditions.py, KAN-225). The API's sentence is German only, so
// the screen says it from the field, in the UI language (KAN-437); a field
// added there without a sentence here is the generic one.
const BLOCKING_FIELDS = new Set([
  'Lagerstatus', 'Bilder', 'Preis', 'Aussenfarbe', 'Aufbau', 'Kilometer', 'InvSetzJahr', 'Energieetikette',
  // KAN-925: what a marketplace's file needs on top (the AutoScout24 file's own field names).
  'Marke', 'Typ', 'VehicleType',
])

export function blockingConditionText(t: TFunction, field: string): string {
  return t(`stockDetail.publishing.blockingCondition.${BLOCKING_FIELDS.has(field) ? field : 'other'}`)
}

/** The condition's short name on a chip (KAN-1265): the board's word in the UI
 * language; a field this screen does not know yet keeps the marketplace's name. */
export function blockingConditionLabel(t: TFunction, field: string): string {
  return BLOCKING_FIELDS.has(field) ? t(`stockDetail.openPoints.notPublished.field.${field}`) : field
}
