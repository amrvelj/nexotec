---
paths:
  - "app/vehicle/services/record_writer_fence.py"
  - "app/vehicle/services/configuration*.py"
  - "app/vehicle/api/configuration.py"
  - "app/configuration_host_registry.py"
  - "app/aftersales/services/car_before_vin.py"
  - "app/aftersales/services/vin_arrival.py"
  - "tests/vehicle/test_kan862_*.py"
  - "tests/vehicle/test_kan935_*.py"
  - "tests/vehicle/test_configuration*.py"
  - "frontend/apps/dms/src/modules/vehicle/components/configurator/?onfiguratorOverlay*"
---
<!-- Maintainer note. KAN-862 (Anto, «record only»), ADR-242 (4), ADR-250. Moved out of
vehicle-configurator-hosts.md by KAN-1051 (2026-12-07) so the full-stack sales scenario does not load it.
Last verified against main@e3ef324 (2026-12-21). -->

# Configurator: the record-only writer, the workshop's guard, the VIN arriving

- **The workshop's host** (Aftersales, order without VIN): `record` only, and a manual configuration only without a
  vehicle-data connection (`allowManual`; ADR-242: `aftersales-car-before-vin.md`).
- **The fence around the role aftersales** (KAN-862; Anto, «record only»): a user who writes `record` configurations
  only never writes one Sales, Stock or Valuation holds (403 `configuration_held_by_another_host`,
  `services/record_writer_fence.py`, hosts handed in by `app/configuration_host_registry.py`), nor anything `build` (403
  `configuration_build_not_permitted`); the workshop's own host is never fenced. A Betrieb without Sales reads and writes
  neither those nor anything `build` (404 to every user who writes record configurations; Vehicle 360's tab 404 too).
- **The workshop's guard on the PATCH** (KAN-916, ADR-250): on a configuration a workshop order or stay names, the
  configuration PATCH refuses an emptied plate and any VIN, whoever writes (`car_identity_kept_by_host`,
  `aftersales-car-before-vin.md`).
- **The VIN arrives on a `record` configuration** (KAN-862, ADR-242 (4)): `vehicle.public.assign_vin_to_record_configuration`
  (`services/configuration_vin_arrival.py`) normalises the VIN, refuses another mode (`configuration_mode_not_allowed`,
  host «service order»), a configuration carrying another VIN (`configuration_vin_differs`) and what is neither a VIN
  nor a chassis number's shape (`vin_invalid`). A pre-1981 car's chassis number is taken (Anto, 2026-12-03; KAN-353's rule
  against the configuration's first registration): its record is `resolve_vehicle_mdm_by_chassis_number` with the
  configuration's make (KAN-535; `chassis_number_requires_make`), and the link is set to that record — the configurator
  never derives one from the number alone (ADR-242 T17). A VIN resolves through `resolve_vehicle_mdm_by_vin` and links as the
  configurator links it. Audit `vin_assigned`, on Vehicle's own sessions, idempotent for the same number. Its one caller
  is Aftersales' «the VIN arrives» (`aftersales-car-before-vin.md`). `find_record_for_configuration_vin` is its read: the
  record it would link, or None, with the same refusals (`vin_names_merged_vehicle` and `chassis_number_requires_make`
  included; only a configuration already linked follows a merge to the survivor, as the retry does) and no write (ADR-242 T20).
- **A wrong VIN is corrected** (KAN-935, ruling 234) by `correct_record_configuration_vin` (`services/configuration_vin_correction.py`)
  only: compare-and-set on the record the host's orders point to, own session, idempotent; refuses a car in this Betrieb's
  stock (409 `vin_already_in_stock`) and a third VIN (409 `configuration_vin_correction_unfinished`). Its undo is
  `revert_record_configuration_vin_correction`. Caller: Aftersales' «VIN korrigieren».
