---
paths:
  - "app/vehicle/api/vehicle_mdm*.py"
  - "app/vehicle/api/lookup.py"
  - "app/vehicle/services/vehicle*.py"
  - "app/vehicle/services/vin_correction.py"
  - "app/vehicle/services/vin_resolution.py"
  - "app/vehicle/services/plate.py"
  - "app/vehicle/services/plate_handover.py"
  - "app/vehicle/services/plate_read_guard.py"
  - "app/vehicle/services/merge.py"
  - "app/vehicle/services/search.py"
  - "app/vehicle/services/lookup.py"
  - "app/vehicle/models/vehicle*.py"
  - "app/vehicle/models/plate.py"
  - "app/vehicle/consumers.py"
  - "app/vehicle/public.py"
  - "app/vehicle/__init__.py"
  - "app/vehicle/*/__init__.py"
  - "app/vehicle/reconciliation.py"
  - "app/vehicle/schemas/vehicle*.py"
  - "app/vehicle/schemas/lookup.py"
  - "app/core/validators.py"
  - "alembic/versions/vehicle/**"
  - "tests/vehicle/test_vehicle_mdm*.py"
  - "tests/vehicle/test_vehicle_plate*.py"
  - "tests/plate_support.py"
  - "tests/vehicle/test_vehicle_merge.py"
  - "tests/vehicle/test_vehicle_lookup.py"
  - "tests/vehicle/test_vehicle_vin_resolution.py"
  - "tests/vehicle/test_shared_lookup_carries_master_data.py"
  - "tests/cross_context/test_vin_normalised_on_every_input.py"
  - "tests/architecture/test_vin_resolution_is_vehicles.py"
  - "tests/vehicle/test_vehicle_history.py"
  - "tests/vehicle/test_vehicle_accessory_end_audited.py"
  - "tests/contact/test_vehicle_party_label_on_summary_changed.py"
  - "tests/sales/test_sales_invoice_plate_handover.py"
  - "tests/vehicle/test_configuration_vin_repair.py"
  - "tests/architecture/test_plate_lookup_is_not_enumerable.py"
  - "tests/architecture/test_plate_in_house_read_callers.py"
  - "tests/architecture/test_vehicle_write_services_have_a_caller.py"
  - "tests/architecture/test_shared_identity_lookup_response_shape.py"
  - "scripts/repair_configuration_vins.py"
  - "frontend/apps/dms/src/**/*ehicle*"
  - "frontend/apps/dms/src/modules/vehicle/components/vehicle-detail/**"
  - "frontend/apps/dms/src/shared/party*"
  - "frontend/apps/dms/src/**/*nventoryChanged*"
  - "frontend/apps/dms/src/utils/vin.ts"
---
<!-- Maintainer note (stripped before Claude sees it). Summarises PRD-Vehicles, ADR-039 and ADR-043
as amended, ADR-045, ADR-075, ADR-085, ADR-103, ADR-107, ADR-112, ADR-114, ADR-119, ADR-121, ADR-131, ADR-160. Cut from vehicle.md by KAN-614 (2026-11-10) to
the invariants. Last verified against main@ddd3bda (2026-12-07). -->

# Vehicle master data (PRD-Vehicles)

## Identity
- **VIN is mandatory in vehicle-mdm** — a pre-1981 car's chassis number aside: a record of its
  own kind, unique with its make (KAN-535, `inventory-purchase.md`). A pre-VIN car is a pipeline stock item in `inventory`
  (ADR-045), promoted on VIN arrival by `inventory/services/pipeline.py::promote_and_flush`
  (idempotent per item; its one production caller is purchase booking, ADR-103).
- **Another context turns a VIN into a record only through `vehicle.public.resolve_vehicle_mdm_by_vin`**
  (KAN-337, `services/vin_resolution.py`): Vehicle's own session, a lost insert race resolved to the
  winner's record (KAN-257), plain data back. No `app/` module outside `app/vehicle` names
  `create_or_get_vehicle_mdm` or copies the race predicate (`test_vin_resolution_is_vehicles.py`).
- **A typed VIN is one spelling in every write** (FR-V-15): upper-cased, whitespace removed —
  `app.core.validators.NormalisedVin` (stock create; then ISO 3779) or
  `NormalisedVinOrChassisNumber` (valuation, configuration, purchase booking, «VIN korrigieren»;
  KAN-535; trade-in, KAN-746); the SPA mirrors it (`utils/vin.ts`).
  vehicle-mdm's own fields take `Vin`, which refuses an unnormalised value rather than fixing it.
  The shared lookup and the list search normalise their query the same way; the lookup answers 404
  for a value that is no VIN — a read, never 422. A refused VIN is named on screen
  (`common.invalidVin`).
- **A pre-1981 chassis number** (Anto): 1–17 letters and digits, accepted on a valuation, a
  configuration, the purchase booking, «VIN korrigieren» or a trade-in (with its configuration,
  KAN-746) only with a first registration before 1981-01-01 — on a configuration PATCH the
  stored VIN and date count for whichever the PATCH leaves out (else 422
  `chassis_number_requires_pre_1981_registration`); stored and printed normalised like a VIN — one
  spelling per car — and **never** finds or links a vehicle-mdm record, created only by the booking
  (`is_chassis_number`). `scripts/repair_configuration_vins.py` (dry run unless `--commit`) cleans
  VINs stored before the rule, once per environment; a pre-1981 car's number stored in another
  spelling is normalised when that gives the one spelling, else kept and listed for a hand correction
  (Anto, KAN-748 option A). A valuation's stored VIN is never edited.
- **A licence plate is never an identifier** — Wechselschild, reassignment, cantonal changes.
  `vehicle_plate` is a child table with validity dates and a `plate_group_id`; an ambiguous lookup
  shows a picker and never guesses.
- Vehicle identity is global; everything licensed about it is not (`vehicle-gateway.md`).
- **The shared identity lookup carries master data for every dealer** (ADR-043, ADR-112, ADR-075):
  `GET /v1/vehicle-mdm/lookup` answers `catalogueVariantId`, `listPrice` and `specification` for a
  known car, with or without a provider contract — never options, colours, tyres or images
  (`test_shared_identity_lookup_response_shape.py`, `test_shared_lookup_carries_master_data.py`).

## The Kontrollschild register is the dealer group's (ADR-039 as amended)
- `vehicle_plate.group_id`; every read and write in `services/plate.py` names the caller's group
  from the token — search, the Plates tab, the lookup's `currentPlate` and the trade-in match
  (`vehicle.public.match_vehicle(group_id=…)`) never see another group's plate (`plate.py` is on
  the group-read allow-list). Reconciliation checks the group against the recording Betrieb's.
- A plate is stored in one spelling (`normalise_kontrollschild`); «current» is the **Swiss** day
  (`plate.swiss_today`), never UTC.
- Recording: a plate current on another car of the group is 409 `plate_current_on_other_vehicle`
  with that car in `details.holders`; **naming that car is a plate read** (the guard below, purpose
  `plate_recording_refused`; past the limit `holdersWithheld`). The answer is the same POST with
  `moveFrom` (the listed assignments with their versions; each ends the day before) or
  `wechselschildWith` (one other car; a group of at most two), serialised per plate by an advisory
  lock. Rows are never deleted — «beenden» ends one under If-Match.
- A sold car's plate is entered at Sales' «Rechnung anfordern», checked by
  `vehicle.public.check_plate_handover` and recorded by the consumer
  `vehicle.plate_on_invoice_requested`; a refusal there is raised — retried, then dead-lettered. The
  incumbent-DMS import (FR-V-08) is not built.
- Audit rows of a plate write carry validity and plate group, **never the plate value**. Every write
  service in `app/vehicle/services` has a production caller
  (`test_vehicle_write_services_have_a_caller.py`).

## A bought stock car's record learns the car (KAN-949)
- `vehicle.record_on_stock_purchase` consumes `inventory.pipeline_vehicle.vin_assigned` (payload since
  KAN-949, additive: `configurationId`, `odometerKm`; `services/stock_purchase_record.py`): links the
  item's configuration to the record (taking the record's VIN when it carries none; one linked to
  another car or naming another VIN is left alone; audited `linked_on_stock_purchase`,
  `configuration.updated`), fills the record's catalogue variant (`matched`) and first registration
  **only where empty** (audited `update`, ADR-119's `summary_changed`), and records the mileage
  (the item's, else the configuration's) as source `stock_purchase` — a source a hand-entered reading
  may not claim (422). A fact from before KAN-949 names no configuration.
- **Cars bought before KAN-949** (KAN-1089): `scripts/backfill_vehicle_record_from_stock_purchase.py`,
  once per environment (README), reads `inventory.public.list_promoted_stock_items` and writes through
  `vehicle.public.backfill_from_stock_purchase` — the consumer's own write (`learn_from_stock_purchase`),
  audited `stock_purchase_backfill`. It records a `stock_purchase` reading only on a record that has none,
  dated the day the car came into stock and judged plausible against the readings of that day
  (`record_odometer_reading(plausible_as_of_reading_date=True)`; every other caller judges against
  today's). `--commit` writes nothing while a `vin_assigned` fact is unapplied
  (`count_unapplied_stock_purchase_facts`): the consumer would add a second reading.

## Plate reads are audited and limited per user (ADR-085)
- Only through `services/plate_read_guard.py::read_plate_history`, never
  `plate.list_plates_for_vehicle` directly; no read of `VehiclePlate` outside `plate.py` /
  `plate_read_guard.py` except the named uses that hand out no plate
  (`test_plate_lookup_is_not_enumerable.py`). Every read and refusal writes an `audit_event`, never
  the plate values. **The one read not counted** (ADR-085 amended, Anto, 2026-11-30): the workshop's
  plates of the cars in its house, `vehicle.public.current_plates_in_house` → `read_current_plates_in_house`
  (Vehicle's own session), audited `plate_read_in_house` per car; with `matching` only the matching plates.
  It trusts its caller, so its callers are a closed list (`test_plate_in_house_read_callers.py`): a new one
  amends ADR-085 first.
- Past `plate_read_limit` distinct cars per `plate_read_window_seconds` (`app/core/config.py`;
  platform-wide by design, **never** a Betrieb setting) the Plates tab is 403
  `plate_read_limit_reached`, a search hit `currentPlateWithheld`; the car page still opens. The
  shared lookup (ADR-043) answers `currentPlate: null` — its shape has no withheld flag.

## Changes and audits
- A VIN change on a car the caller's Betrieb holds in stock is refused (KAN-667, ADR-160; own Betrieb only, never another's; the
  projection plus unapplied facts, outbox first — `inventory-vin-correction.md`, `events-stock-sales.md`).
- **A changed label is an event** (ADR-119): `update_vehicle_mdm` publishes
  `vehicle.vehicle_mdm.summary_changed` in its own transaction whenever a field
  `vehicle.public.VehicleSummary` carries changes — and only then (a Stammnummer, a status, a first
  registration in the same year, a refused write publish nothing); payload `vehicleId`, `version`,
  `changedFields` and the whole `summary`; `tenant_id` null (vehicle-mdm is global). After creation a
  record's `catalogue_variant_id` is written only by KAN-949's
  `vehicle.record_on_stock_purchase` and KAN-1089's backfill through the same write (below). Any new writer of a summary field calls `publish_summary_changed_if_changed` with the
  summary read before its write. **Ruled exception:** a brand rename publishes nothing; contacts'
  Vehicles tabs catch up by the nightly label refresh (Anto;
  `test_a_brand_rename_reaches_the_vehicles_tab_the_next_morning`).
- **A bought car's VIN is corrected from Stock** (KAN-557): `vehicle.public.correct_vehicle_vin`
  (`services/vin_correction.py`), a pre-1981 chassis number too (`inventory-vin-correction.md`).
- Every identity PATCH writes an `update` audit row (changed fields before/after, camelCase; none
  for a no-op). `"vin": null` or `"vehicleStatus": null` is 422; a duplicate VIN or Stammnummer is a
  409 naming the field — any other integrity error is not reported as a duplicate.
- **Any Betrieb may end a recorded accessory** (the car is shared; Anto): `validTo` = today in
  Switzerland, audited under the ending Betrieb and, when another recorded it, under that one too;
  the row is never deleted (FR-V-13).
- **The FR-V-12 merge** (endpoint, refusals, what follows it in Contacts, Stock and Aftersales): `vehicle-merge.md`.
- **Vehicle never reads or writes `VehicleParty`** (KAN-634, ADR-131 (5)): the Vehicle 360's
  «Allocate to contact» (`POST /v1/vehicle-mdm/{id}/allocate`) and holders
  (`GET /v1/vehicle-mdm/{id}/party-roles`) are served from the composition root
  `app/api/v1/vehicle_parties.py`, same paths and shapes; no `app/vehicle` module outside
  `reconciliation.py` (ADR-107) imports `app.contact`.
