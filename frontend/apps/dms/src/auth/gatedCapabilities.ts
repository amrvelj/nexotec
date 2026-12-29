/**
 * KAN-430 — the permission-matrix rows a screen asks about before it offers
 * a write (`useCanWrite`). Names only, never which role holds them: the
 * answer is the server's (`LoginResponse.writableCapabilities`, from
 * `CAPABILITY_MATRIX`). A name is added here when a screen first asks about
 * it; `tests/platform/test_writable_capabilities.py` checks every one is a matrix row.
 * A module of its own, importing nothing, so test fixtures can read it.
 */
export const GATED_CAPABILITIES = [
  'ai_prompts',
  'branding',
  'configurations',
  'contact_customer_role',
  // KAN-914: the contact groups a Betrieb uses — any role reads them, the Betriebs-Admin switches them.
  'contact_entry_settings',
  'contact_send_dialog',
  'contact_vehicle_links',
  // KAN-1259: «+ Neu» offers «Kontakt» only to a role that writes contacts.
  'contacts',
  'data_export',
  'dealership_settings',
  // KAN-872: «Leserechte» — the Betriebs-Admin sets what each role may read.
  'dealership_users',
  'document_templates',
  'integration_connections',
  'labour_rates',
  'locations',
  'marketplace_publishing',
  'number_ranges',
  // KAN-1873: a person's own absences, and those of the people they lead — every role but the auditor's.
  'own_time',
  // KAN-1006 PR-2: «Abschreiben» on T11 — the role parts and the manager (ruling 193).
  'parts',
  // KAN-963: Parts' articles and prices (and what Parts keeps about a supplier) — the role parts
  // and the manager write (ruling 204).
  'parts_articles',
  // KAN-963: Parts' article groups, units and reasons — the manager writes.
  'parts_master_data',
  'planner',
  'planner_resources',
  'publishing_profile',
  'reference_lists',
  'sending_identities',
  'service_packages',
  'sales_contracts',
  'sales_offers',
  'service_orders',
  // KAN-914: no category is delegated any more — the row alone decides.
  'standard_texts',
  'stock_acquisition',
  'stock_condition',
  'stock_items',
  'stock_vin_correction',
  'team_time',
  'ui_translations',
  // KAN-1435: the Betrieb's own list «Abzüge».
  'valuation_deduction_presets',
  'valuation_use_reversal',
  // KAN-928: «Kontakt zuordnen» on a valuation.
  'valuations',
  'vehicle_mdm',
  // KAN-814 part 4b: the technician's clock — on a phone, the start page opens his day (P1).
  'workshop_clock',
  // KAN-1872: a person's working patterns — the person and the superior read them, the Betriebs-Admin writes.
  'working_patterns',
  // KAN-1872: the fixed breaks and pattern templates — the Betriebs-Admin alone reads and writes them.
  'worktime_settings',
] as const
export type GatedCapability = (typeof GATED_CAPABILITIES)[number]
