---
paths:
  - "app/vehicle/api/configuration.py"
  - "app/vehicle/api/identification.py"
  - "app/vehicle/services/configuration*.py"
  - "app/vehicle/services/host_configuration.py"
  - "app/vehicle/services/identification*.py"
  - "app/vehicle/services/matching.py"
  - "app/vehicle/services/plate_lookup_cache.py"
  - "app/vehicle/models/configuration.py"
  - "app/vehicle/models/spec_block.py"
  - "app/vehicle/models/plate_lookup_cache.py"
  - "app/sales/services/snapshot.py"
  - "app/vehicle/schemas/configuration.py"
  - "app/vehicle/schemas/identification.py"
  - "app/vehicle/schemas/spec_block.py"
  - "tests/vehicle/test_configuration*.py"
  - "tests/configuration_test_support.py"
  - "tests/**/test_configurator_*.py"
  - "tests/vehicle/test_vehicle_identification*.py"
  - "tests/vehicle/test_vehicle_configuration_retention.py"
  - "tests/vehicle/test_vehicle_matching.py"
  - "tests/vehicle/test_kan240_configuration_heal.py"
  - "tests/architecture/test_spec_block_carriers_do_not_drift.py"
  - "tests/architecture/test_configuration_never_writes_vehicle_mdm.py"
  - "tests/architecture/test_sales_routers_carry_entitlement_gate.py"
  - "frontend/apps/dms/src/modules/vehicle/components/configurator/**"
  - "frontend/apps/dms/src/modules/vehicle/configurationOptions*"
  - "frontend/apps/dms/src/test/screens/configurationLabelColumns*"
  - "frontend/apps/dms/src/modules/vehicle/test/configuratorFixtures.ts"
  - "frontend/apps/dms/src/i18n/locales/*/configurator.json"
  - "frontend/apps/dms/src/modules/stock/**/*onfigurat*"
  - "frontend/apps/dms/src/modules/stock/components/AddToPipelineButton.tsx"
  - "tests/vehicle/test_kan862_*.py"
  - "tests/vehicle/test_kan936_*.py"
  - "tests/vehicle/test_kan1090_*.py"
---
<!-- Maintainer note (stripped before Claude sees it). Summarises PRD-Configurator v1.4 (ADR-068…ADR-072,
the host/mode matrix), ADR-041, ADR-083, ADR-114, ADR-121. Cut from vehicle.md by KAN-614 (2026-11-10)
to the invariants. Last verified against main@e3ef324 (2026-12-21). -->

# The configurator (PRD-Configurator v1.4; ADR-068 … ADR-072)

## The entity
- **ADR-068** — a configuration is a first-class entity with its own id, referenced by an offer, a
  stock item, a valuation or a vehicle. No list screen, no nav entry.
- **ADR-069** — provider-backed; manual configuration stays as the off-catalogue path (grey
  imports, oldtimers, anything auto-i-dat does not cover).
- **ADR-070** — a configuration **never writes vehicle-mdm** (`test_configuration_never_writes_vehicle_mdm.py`);
  it attaches to a pipeline stock item, a valuation, or an existing vehicle when a VIN is known.
- **ADR-071** — one specification block, three carriers: the catalogue variant, the configuration,
  the host's frozen snapshot (`sales/services/snapshot.py::freeze_vehicle_snapshot`, under `spec`).
  A field on one and not the others is a defect (`test_spec_block_carriers_do_not_drift.py`).
- **ADR-072** — packages, exclusions and extra conditions are stored and shown, never enforced: a
  conflict warns, never blocks.
- The configurator is a Sales **and Aftersales** surface: every route of `api/configuration.py` and
  `api/identification.py` is behind the router-level gate «Sales or Aftersales»
  (`require_any_entitlement`; 404 with neither; `test_sales_routers_carry_entitlement_gate.py`) —
  the workshop order identifies a car without its VIN through it (KAN-862; Anto, 2026-12-02). Two
  matrix rows: «record_configurations» (sales, aftersales, inventory) opens the write routes,
  «configurations» (sales, inventory) is needed for anything `build` — the role aftersales writes
  `record` only (403 `configuration_build_not_permitted`; Anto, «record only»).
- `GET /v1/configurations/vehicle-link?vin=` answers the record a save will link, by the save's own rule
  (`configuration.vehicle_linked_by_vin`; survivor of a merge; 404 for none or a non-VIN), gated like the
  configuration writes (ADR-329, KAN-1090).

## Retention (Anto)
A configuration no host ever took is deleted 30 days after creation; one a host took is kept for
good. `first_taken_at` is stamped (never moved or cleared) by vehicle's consumers of the hosts' own
facts (`sales.offer|contract.configuration_attached`, `inventory.stock_item.added` /
`.configuration_attached`, `valuation.created`, `aftersales.service_order.configuration_attached`). The daily
`vehicle.configurations.purge_unattached` also asks Sales, Stock, Valuation and the workshop through their read-only `referenced_configuration_ids` — handed in
by `app.configuration_host_registry.CONFIGURATION_HOSTS`, never imported by vehicle (ADR-131, KAN-633) — counts
one linked to a registered car as held, stamps every held one, and deletes the rest past 30 days —
each in its own transaction, with an audit row and `vehicle.configuration.discarded` — then blanks
the personal values earlier audit rows copied through `app.core.audit.redact_audit_values`, the
log's one sanctioned rewrite (ADR-121); discarding a host's failed copy does the same. A copy
(FR-C-11) is a new configuration, unstamped until taken. Residual race (the service's docstring): one
past 30 days that a host attaches while the job runs is deleted under it, and the host's
reconciliation reports the dangling reference.

## Hosts and modes
Which host offers which mode, and how a host reads and copies a configuration: `vehicle-configurator-hosts.md`.

## Identification (FR-C-02; `services/identification*.py`, `GET /v1/vehicle-identification`)
- One input, rungs by kind: **VIN** → vehicle-mdm, then `identify_by_vin` only where the
  connection's probed `vin` row is granted (no row is not granted; not in the test licence) — else
  the note `vin_decode_not_entitled` and no call. **Kontrollschild** → the provider first (ADR-114,
  never vehicle-mdm's plate register) behind the per-tenant plate-lookup cache (30-day TTL, daily
  purge). It is listed once, to its own Betrieb (Anto, 24.12.2026, KAN-1169): `GET …/vehicle-identification/plate-lookups`
  under the identification's gate, one line per plate and car, newest first, shown under the empty field (`PlateLookupList`; a
  click looks the plate up as typed, from the kept answer) — no export, no second listing
  (`test_plate_lookup_is_not_enumerable.py`). A Vehicle Build answer is read **by car** (ADR-252: key Stammnummer, else VIN,
  else Typenschein + first registration): one car's named variants are its candidates — several are
  «Ausstattung wählen», never a Wechselschild; several cars the picker, each with its variants and VIN;
  a conflict is each Stammnummer–Typenschein pair, so its two sides are never merged. **Stammnummer**
  → vehicle-mdm, `identify_by_vrn`, then the cache. **Typenschein / Werkscode** → one provider page
  merged with the stored variants.
- The cache is filled by a plate lookup only, **whole or not at all** — a part would later read as
  the whole truth about the plate; a `vrn` answer never fills it. Each row keeps the stored variant
  the answer named (`model_variant_id`, KAN-592) and the VIN (KAN-919, Anto): a hit reads as the live
  answer did, and picking a record offers its variants without a `vehiclecatalog` call. A row without one (older, or a variant no longer stored) answers from the
  stored variants at its Typenschein and calls only when none are stored, each time, then without the note
  `plate_cache_hit` («nicht erneut verrechnet»).
- Every variant a rung returns is stored (master data, each upsert in a savepoint, a lost race
  re-read in a fresh savepoint up to four attempts — KAN-593); the stored rows are a cache of
  what was seen, never the source. `vehicle.plate_lookup.conflicted` names only records carrying
  a Stammnummer, once per provider answer (no per-day dedupe, KAN-593).
- Refusals and failures are **notes, never errors** (`provider_*`, `plate_lookup_*`, `vin_decode_*`;
  `configurator.identify.notes.*`); the rung falls through to what we hold. `*_not_entitled` = nothing sent (the
  licence row), `*_refused` = the provider's own 403, «Abfrage vom Anbieter abgelehnt» (KAN-933); never one for the other.
  **Several hits are a picker, never a choice**; the best match (`find_best_match`) is a proposal,
  confirmed through `confirmedBestMatchCode`. A Wechselschild is informational blue (ADR-114).
- A configuration's read carries `energyRating`: the variant's rating for the first-registration
  year, else the model year, else the newest held.

## Fields
- **The five coded fields** (`vehicleKind`, `fuelType`, `bodyStyle`, `drivetrain`, `transmission`)
  are never empty by an advisor's hand (Anto): locked on a provider configuration (422
  `coded_field_locked`; the same value is accepted); a manual configuration needs all five (422
  `coded_fields_required`) and cannot clear one. They and the spec-block reference fields take only
  an active value of their reference list. An empty one whose code Nexotec has not mapped says so
  (`unmappedCodes`, `vehicle-catalogue.md`), except where the advisor set or cleared it and under PresentMode.
- Every other nullable field clears with an explicit `null` on PATCH; an absent field is left alone.
  The configure phase's VIN field, emptied, saves `vin: null`, which drops the vehicle link.
  `catalogueVariantId`, `catalogueMatchStatus` and `spec: null` still mean "leave alone".
- **The advisor's own value stays theirs** (KAN-1612, ADR-NEW-1612): a provider configuration's first save takes the
  spec fields sent over the variant's copy, as every PATCH does; one that differs joins `overridden_fields` and the
  audit. The column holds the model's names (`weight_empty_kg`), `overriddenFields` and the re-sync's `field` answer the
  API's, as `spec` does; the screen sends back only names it has a field for (an unknown one as `null` would erase).
- **An unsaved car shows what the save will copy** (KAN-1316, ADR-NEW-1316): opening it stores the provider's full
  data (ADR-123), so the configurator then reads the stored variant again (`useOpenedCatalogueValues`; no provider
  call) into the draft, never over a field the advisor changed; those values do not count as typed. A saved one
  changes only by re-sync.
- **Re-sync (FR-C-16)** is only ever the advisor's request: disagreeing fields listed, overrides
  marked, only chosen fields applied.
- Audit rows name a field by its camelCase API name; older rows keep their snake_case keys (the log
  is append-only).
