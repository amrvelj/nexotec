---
paths:
  - "app/vehicle/api/vehicle_mdm*.py"
  - "app/vehicle/api/lookup.py"
  - "app/vehicle/services/vehicle*.py"
  - "app/vehicle/services/vin_correction.py"
  - "app/vehicle/services/vin_resolution.py"
  - "app/vehicle/services/*plate*.py"
  - "app/vehicle/models/sale_plate.py"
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
  - "tests/architecture/test_vehicle_write_services_have_a_caller.py"
  - "tests/architecture/test_shared_identity_lookup_response_shape.py"
  - "scripts/repair_configuration_vins.py"
  - "frontend/apps/dms/src/**/*ehicle*"
  - "frontend/apps/dms/src/modules/vehicle/components/vehicle-detail/**"
  - "frontend/apps/dms/src/shared/party*"
  - "frontend/apps/dms/src/modules/sales/**/*nventoryChanged*"
  - "frontend/apps/dms/src/shared/vin.ts"
  - "tests/vehicle/test_kan1129_*.py"
  - "app/vehicle/services/stock_purchase_record.py"
  - "scripts/*vehicle_record*.py"
  - "tests/cross_context/test_*vehicle_record*.py"
  - "tests/vehicle/test_kan461_vehicle_grid.py"
  - "tests/vehicle/test_kan950_*.py"
---
<!-- Maintainer note. Summarises PRD-Vehicles, ADR-039 and ADR-043
as amended, ADR-045, ADR-075, ADR-103, ADR-107, ADR-112, ADR-114, ADR-119, ADR-121, ADR-131, ADR-160, ADR-325, ADR-328, ADR-361 (superseding ADR-085), ADR-441. Cut from vehicle.md by KAN-614 (2026-11-10) to
the invariants. Last verified against main@e3ef324 (2026-12-21). -->

# Vehicle master data (PRD-Vehicles)

## Identity
- **VIN is mandatory in vehicle-mdm** — a pre-1981 car's chassis number aside: a record of its
  own kind, unique with its make (KAN-535, `inventory-purchase.md`). A pre-VIN car is a pipeline stock item in `inventory`
  (ADR-045), promoted on VIN arrival by `inventory/services/pipeline.py::promote_and_flush`
  (idempotent per item; called only by purchase booking, ADR-103).
- **Another context turns a VIN into a record only through `vehicle.public.resolve_vehicle_mdm_by_vin`**
  (KAN-337, `services/vin_resolution.py`): Vehicle's own session, a lost insert race resolved to the
  winner's record (KAN-257), plain data back. No `app/` module outside `app/vehicle` names
  `create_or_get_vehicle_mdm` or copies the race predicate (`test_vin_resolution_is_vehicles.py`).
- **A typed VIN is one spelling in every write** (FR-V-15): upper-cased, whitespace removed —
  `app.core.validators.NormalisedVin` (stock create; then ISO 3779) or
  `NormalisedVinOrChassisNumber` (valuation, configuration, purchase booking, «VIN korrigieren»;
  KAN-535; trade-in, KAN-746); the SPA mirrors it (`shared/vin.ts`).
  vehicle-mdm's own fields take `Vin`, refusing an unnormalised value.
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
  shows a picker, never guesses.
- Vehicle identity is global; everything licensed about it is not (`vehicle-gateway.md`).
- **The shared identity lookup carries master data for every dealer** (ADR-043, ADR-112, ADR-075):
  `GET /v1/vehicle-mdm/lookup` answers `catalogueVariantId`, `listPrice` and `specification` for a
  known car (by number: the group's only, KAN-1672), with or without a provider contract — never options, colours, tyres or images
  (`test_shared_identity_lookup_response_shape.py`, `test_shared_lookup_carries_master_data.py`).

## The Kontrollschild register
The group's register, recording, ending, a sold car's plate from its contract and why a plate read is a plain read
(ADR-039 as amended, ADR-361): `vehicle-plates.md`.

## Changes and audits
- A VIN change on a car the caller's Betrieb holds in stock is refused (KAN-667, ADR-160; own Betrieb only, never another's; the
  projection plus unapplied facts, outbox first — `inventory-vin-correction.md`, `events-stock-sales.md`).
- **A changed label is an event** (ADR-119): `update_vehicle_mdm` publishes
  `vehicle.vehicle_mdm.summary_changed` in its own transaction whenever a field
  `vehicle.public.VehicleSummary` carries changes — and only then (a Stammnummer, a status, a first
  registration in the same year, a refused write publish nothing); payload `vehicleId`, `version`,
  `changedFields` and the whole `summary`; `tenant_id` null (vehicle-mdm is global). After creation only
  KAN-949's consumer and KAN-1089's backfill (`vehicle-stock-purchase.md`) write a record's `catalogue_variant_id`. Any new writer of a summary field calls `publish_summary_changed_if_changed` with the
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
  `reconciliation.py` (ADR-107) imports `app.contact`. Allocating asks `vehicle_mdm`, as every other write of the
  car (one flag in `buildVehicleRowMenu`); ending an entry asks `contact_vehicle_links` (KAN-1649).
