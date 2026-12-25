---
paths:
  - "app/vehicle/services/group_vehicle.py"
  - "app/vehicle/services/search.py"
  - "app/vehicle/services/lookup.py"
  - "app/vehicle/models/group_vehicle.py"
  - "app/vehicle/consumers.py"
  - "app/group_vehicle_fill.py"
  - "scripts/backfill_group_vehicle.py"
  - "app/sales/services/configuration_reference.py"
  - "app/aftersales/services/configuration_reference.py"
  - "frontend/apps/dms/src/modules/vehicle/pages/VehiclesListPage*"
  - "tests/**/test_kan1339_*.py"
  - "tests/group_vehicle_*.py"
---
<!-- Maintainer note. KAN-1339 (Anto, 2026-12-22, option A), KAN-1112 (Anto, 2026-12-15, option 1);
ADR-NEW-1339, amending ADR-043. -->

# Which cars the list «Fahrzeuge» shows (KAN-1339, ADR-NEW-1339)

- **Lookup yes, list no** (ADR-043 as amended): the list, its count, its filters and free text show only the
  cars the Betrieb or its dealer group has dealt with. Any other car is found by its full VIN (or
  Stammnummer), and then shows what ADR-043 allows. A Kontrollschild resolves in the group's register
  (KAN-467). A vehicle number resolves in the search box only for a car the group knows: it runs on, so it
  could be counted through.
- «Dealt with» is `vehicle_group_vehicle` (group, record), Vehicle's own table, only ever added to: a sold
  car stays. Written in the same transaction by Vehicle's own writes (create, plate, mileage, accessory,
  configuration link) and by seven idempotent consumers of the other contexts' facts
  (`group_vehicle.CONSUMERS`): bought into stock, workshop order, valuation, trade-in on an offer or
  contract, a contact's vehicle link. **A new way a context comes to name a record needs its fact there and
  its reader in `app/group_vehicle_fill.py`**, never a query from Vehicle (rule 2).
- The list also counts a fact still pending in the outbox: staging runs no worker.
- **No manual step on a deploy:** the fill (`app/group_vehicle_fill.py`) is the daily job
  `vehicle.group_vehicles.fill` (first poll after the deploy) and a step of `scripts/staging_start.py`. Until
  its first run is recorded (`vehicle_group_vehicle_fill`) the list also reads Vehicle's own rows of the
  caller's group - never the whole register.
- Vehicle's reconciliation reports a car an owner's row names that its group's list misses.
- A test that writes a record straight to the database states who knows it: `tests/group_vehicle_support.py`.
