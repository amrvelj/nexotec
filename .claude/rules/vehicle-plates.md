---
paths:
  - "app/vehicle/services/*plate*.py"
  - "app/vehicle/models/plate.py"
  - "app/vehicle/models/sale_plate.py"
  - "app/vehicle/api/vehicle_mdm*.py"
  - "app/vehicle/services/vehicle*.py"
  - "app/vehicle/services/search.py"
  - "app/vehicle/services/lookup.py"
  - "app/vehicle/services/merge.py"
  - "app/vehicle/consumers.py"
  - "app/vehicle/public.py"
  - "app/vehicle/reconciliation.py"
  - "app/vehicle/schemas/vehicle*.py"
  - "app/vehicle/api/lookup.py"
  - "app/vehicle/schemas/lookup.py"
  - "app/core/validators.py"
  - "tests/vehicle/test_vehicle_lookup.py"
  - "tests/vehicle/test_vehicle_mdm*.py"
  - "tests/vehicle/test_kan461_vehicle_grid.py"
  - "tests/vehicle/test_vehicle_merge.py"
  - "tests/architecture/test_shared_identity_lookup_response_shape.py"
  - "alembic/versions/vehicle/**"
  - "tests/vehicle/test_vehicle_plate*.py"
  - "tests/plate_support.py"
  - "tests/vehicle/test_kan1129_*.py"
  - "tests/sales/test_sales_invoice_plate_handover.py"
  - "tests/architecture/test_plate_lookup_is_not_enumerable.py"
  - "tests/architecture/test_vehicle_write_services_have_a_caller.py"
  - "app/aftersales/services/car_names.py"
  - "app/aftersales/services/technician_day.py"
  - "frontend/apps/dms/src/**/*ehicle*"
  - "frontend/apps/dms/src/modules/vehicle/components/vehicle-detail/**"
---
<!-- Maintainer note. Split out of vehicle-mdm.md by KAN-1662 (2026-12-29), which was full; the rulings
are unchanged. ADR-039 as amended, ADR-361 (superseding ADR-085). -->

# Vehicle: the Kontrollschild register

## The register is the dealer group's (ADR-039 as amended)
- `vehicle_plate.group_id`; every read and write in `services/plate.py` names the caller's group
  from the token: search, the Plates tab, the lookup's `currentPlate`, the Vehicle 360 read's `currentPlate`
  and the trade-in match (`vehicle.public.match_vehicle(group_id=…)`) never see another group's plate (`plate.py` is on
  the group-read allow-list). Reconciliation checks the group against the recording Betrieb's.
- A plate is stored in one spelling (`normalise_kontrollschild`); «current» is the **Swiss** day
  (`plate.swiss_today`), never UTC.
- Recording: a plate current on another car of the group is 409 `plate_current_on_other_vehicle`
  with that car in `details.holders`, named plainly (ADR-361). The answer is the same POST with
  `moveFrom` (the listed assignments with their versions; each ends the day before) or
  `wechselschildWith` (one other car; a group of at most two), serialised per plate by an advisory
  lock. Rows are never deleted — «beenden» ends one under If-Match.
- A sold car's plate is typed on its contract, checked by `vehicle.public.check_plate_handover`, and
  recorded from `sales.contract.plate_recorded` (`services/sale_plate.py`, KAN-1379): the contract's latest
  statement (`revision`) wins; the assignment it replaces was never true and is voided (`valid_to` the day
  before `valid_from`: «berichtigt, war nie gültig»), only while open and only the contract's own
  (`vehicle_sale_plate`; for a contract invoiced earlier, the one recorded since its invoice request), never
  an entry made in Vehicles. Whatever asks which plate a car has, or had, leaves voided rows out (`WAS_VALID`,
  `was_valid`); only the car's own history shows them. A refusal is raised: retried, then dead-lettered.
  `vehicle.plate_on_invoice_requested` serves the older facts. The incumbent-DMS import (FR-V-08) is not built.
- `source` (`register`, `workshop_before_vin`) and «Neuer Auftrag»: `aftersales-car-before-vin.md`.
- Audit rows of a plate write carry the plate, validity and plate group (KAN-1169); its facts
  `vehicle.vehicle_plate.recorded` / `.ended` carry car and validity, **never the plate value**. Every write
  service of Vehicle has a production caller (`test_vehicle_write_services_have_a_caller.py`).

## A plate read is a plain read (ADR-361 supersedes ADR-085; Anto, 2026-12-11)
- Plates are not restricted: no per-user limit, no refusal, no withheld flag and **no
  audit row** for a read. Every read of `VehiclePlate` lives in `services/plate.py` and names the
  caller's group (`test_the_plate_table_is_read_only_in_plate_py`; its named exceptions hand out no
  plate); the plate routes read through it
  (`test_plate_lookup_is_not_enumerable.py::test_every_plate_read_route_reads_through_plate_py`).
  The Vehicles grid shows each car's current plate (Anto, 2026-12-15, KAN-1168), kept on the group's own list row
  (`plate.current_plate_of`; `vehicle-list-values.md`) - never the register listed alone.
  Other contexts read a car's current plate through `vehicle.public.current_plates` (plain values,
  the caller's group): the workshop (`car_names.py`, `technician_day`, `workshop_read`), the billing package (`current_plate_for_billing_package`), and
  Stock's grid, item reads (the detail header) and group stock row (ADR-384: Stock binds its sort and filter per
  request from those values and stores no plate).
