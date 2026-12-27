/**
 * The canonical reference lists a `platform_admin` administers on
 * `/platform/content/reference` (UI spec Screen Inventory, FR-V-11).
 *
 * **Hardcoded on purpose, for now.** No endpoint enumerates the list codes —
 * `GET /v1/reference-data/{list_code}` reads the values of one known list and
 * `GET /v1/reference-data?listCodes=…` those of several (KAN-940) — and `reference_list` carries nothing
 * but the code (no label, no description). A dealer never creates a list,
 * only values; the set below is frozen by spec and by the seed migrations
 * that create it:
 *   - WP-1 shell seed        (alembic c9654d846ac9)  — 8 lists
 *   - vehicle catalogue seed (alembic platform/6ba0a99ed5c4) — 16 lists
 *   - configurator C-A       (alembic platform/a3d9c1e58f27) — 3 lists (KAN-39)
 *   - country list           (alembic platform/d7b1f4e02a96) — 1 list (KAN-32)
 *   - business master data   (alembic platform/e1f7a3c9b2d4) — 2 lists (KAN-203)
 *   - type-approval class    (alembic platform/5d1f8a3c7e42) — 1 list (KAN-587;
 *     `vehicle_class` became the size class there)
 *   - contact groups         (alembic platform/d72281c678c0) — 1 list (KAN-466)
 * PRD-Vehicles §"Canonical lists to administer (v1)" and
 * PRD-Configurator §"The canonical code map" name them too; PRD-Contacts
 * §"Reference lists" now names `country` (nationality + address country).
 *
 * A follow-up ticket adds the read endpoint so this stops being a
 * client-side constant; until then, a list added server-side does not
 * appear here until this array is updated.
 */
export const REFERENCE_LIST_CODES = [
  // WP-1 shell seed (c9654d846ac9)
  'vehicle_type',
  'fuel_type',
  'body_style',
  'drivetrain',
  'transmission',
  'exterior_color',
  'interior_color',
  'oem_affiliations',
  // vehicle catalogue seed (platform/6ba0a99ed5c4)
  'vehicle_kind',
  // KAN-587 (platform 5d1f8a3c7e42): the size class (Kleinwagen … Luxusklasse) …
  'vehicle_class',
  // … and the type-approval class (M1, N1, L3e, L1e) it held until then
  'homologation_class',
  'colour',
  'colour_type',
  // KAN-211 (platform 4c8e1f2a9d57): the upholstery type the advisor names by hand
  'interior_colour_type',
  'tyre_type',
  'axle_position',
  'option_group',
  'equipment_feature',
  'accessory_type',
  'energy_efficiency_category',
  'emission_standard',
  'consumption_norm',
  'registration_status',
  'vehicle_status',
  'custody_event_type',
  'party_role',
  // configurator C-A seed (platform/a3d9c1e58f27) — KAN-39
  'engine_cycle',
  'valuation_classification',
  'option_relation_type',
  // country seed (platform/d7b1f4e02a96) — KAN-32
  'country',
  // business master data (platform/e1f7a3c9b2d4) — KAN-203
  'legal_form',
  'association_membership',
  // where a catalogue colour sits, FarbArt's target (platform/b13e074523d7) — KAN-75
  'colour_area',
  // contact groups, switched on per Betrieb in Dealer Administration (platform/d72281c678c0) — KAN-466
  'contact_group',
] as const

export type ReferenceListCode = (typeof REFERENCE_LIST_CODES)[number]

export const DEFAULT_REFERENCE_LIST: ReferenceListCode = 'fuel_type'

export function isReferenceListCode(value: string | null | undefined): value is ReferenceListCode {
  return value != null && (REFERENCE_LIST_CODES as readonly string[]).includes(value)
}
