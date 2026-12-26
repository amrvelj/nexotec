---
paths:
  - "app/vehicle/services/group_vehicle.py"
  - "app/vehicle/services/search.py"
  - "app/vehicle/services/lookup.py"
  - "app/vehicle/api/lookup.py"
  - "app/vehicle/models/group_vehicle.py"
  - "app/vehicle/consumers.py"
  - "app/group_vehicle_fill.py"
  - "scripts/backfill_group_vehicle.py"
  - "app/sales/services/configuration_reference.py"
  - "app/aftersales/services/configuration_reference.py"
  - "frontend/apps/dms/src/modules/vehicle/pages/VehiclesListPage*"
  - "tests/**/test_kan1339_*.py"
  - "tests/vehicle/test_kan1672_*.py"
  - "tests/group_vehicle_*.py"
---
<!-- Maintainer note. KAN-1339 (Anto, 2026-12-22, option A), KAN-1112 (Anto, 2026-12-15, option 1);
KAN-1672 (Anto); ADR-043 as amended 2026-12-26. -->

# Which cars the list «Fahrzeuge» shows (KAN-1339, ADR-043 as amended)

- **Lookup yes, list no** (ADR-043 as amended): the list, its count, its filters and free text show only the
  cars the Betrieb or its dealer group has dealt with. Any other car is found by its full VIN or its
  Stammnummer, in the search box as in `/vehicle-mdm/lookup`, and then shows what ADR-043 allows. A
  Kontrollschild resolves in the group's register (KAN-467). Narrowing a lookup is Anto's to rule, and
  then on both routes.
- **A whole vehicle number finds only a car the group knows** (KAN-1672), on both routes, through
  `group_vehicle.known_vehicle_by_number` (the list's rule, never a second one). Another car's number
  answers exactly like one that does not exist: the lookup's 404, the search's empty page. A merged-away
  number finds its record when the group knows the car it was merged into.
- «Dealt with» is `vehicle_group_vehicle` (group, record), Vehicle's own table, only ever added to: a sold
  car stays, and so does a car named by a VIN typed wrong and corrected since (KAN-935): Vehicle cannot ask
  whether another context still names it. Written in the same transaction by Vehicle's own writes (create, plate, mileage, accessory,
  configuration link) and by seven idempotent consumers of the other contexts' facts
  (`group_vehicle.CONSUMERS`): bought into stock, workshop order, valuation, trade-in on an offer or
  contract, a contact's vehicle link. **A new way a context comes to name a record needs its fact there and
  its reader in `app/group_vehicle_fill.py`**, never a query from Vehicle (rule 2).
- The list also counts a fact still pending in the outbox: staging runs no worker.
- The same row carries what the list sorts and filters by (KAN-1112): `vehicle-list-values.md`.
- **No manual step on a deploy:** the fill (`app/group_vehicle_fill.py`) is the daily job
  `vehicle.group_vehicles.fill` (first poll after the deploy) and a step of `scripts/staging_start.py`. Until
  its first run is recorded (`vehicle_group_vehicle_fill`) the list also reads Vehicle's own rows of the
  caller's group - never the whole register.
- Vehicle's reconciliation reports a car an owner's row names that its group's list misses.
- A test that writes a record straight to the database states who knows it: `tests/group_vehicle_support.py`.
