---
paths:
  - "app/vehicle/services/host_configuration.py"
  - "app/vehicle/api/configuration.py"
  - "app/vehicle/services/configuration*.py"
  - "app/sales/services/deal_editing.py"
  - "app/inventory/services/stock_item.py"
  - "app/inventory/services/configuration_*.py"
  - "app/valuation/services/valuation.py"
  - "tests/**/test_configurator_*.py"
  - "tests/vehicle/test_configuration*.py"
  - "frontend/apps/dms/src/modules/vehicle/components/configurator/?onfiguratorOverlay*"
  - "frontend/apps/dms/src/modules/vehicle/components/configurator/HostConfigurationCard*"
  - "frontend/apps/dms/src/modules/vehicle/components/configurator/?onfigurat*Hosts*"
  - "frontend/apps/dms/src/modules/sales/pages/OfferWorkspace.configuration*"
  - "frontend/apps/dms/src/modules/stock/**/*onfigurat*"
  - "frontend/apps/dms/src/modules/stock/components/AddToPipeline*"
  - "frontend/apps/dms/src/**/DealWorkspaceContainers.tsx"
---
<!-- Maintainer note. PRD-Configurator v1.4 (the host/mode matrix), ADR-083. Moved out of
vehicle-configurator.md by KAN-615 (2026-11-13). Last verified against main@2b15507 (2026-11-30). -->

# Configurator hosts and modes (PRD v1.4, + the pending contract of ADR-083)

- Stock → add to pipeline: both (`build` factory order, `record` bought in) · Stock → «Konfiguration
  zuordnen» (no configuration yet): both, `record` first, VIN prefilled · Stock → «Konfiguration
  bearbeiten» on every item with one that no contract reserves: its own mode only, its PATCH the only
  write (a reserved item shows «Vertrag bearbeiten» disabled: a signed contract is frozen) · Offer
  and pending contract → new configuration: `build` only; → trade-in: `record`, via the valuation
  path · Valuation → `record` only · Aftersales → order without VIN: `record` only, a manual configuration only without a vehicle-data
  connection (`allowManual`; ADR-242: `aftersales-car-before-vin.md`).
- The entity supports both modes; **the host decides** — never bake a mode switch into the offer
  overlay. Each host enforces it at its API (422 `configuration_mode_not_allowed`) and the overlay
  takes `allowedModes`.
- Hosts read only through `vehicle.public.get_configuration_for_host` (Stock's label refresh through
  `get_configuration_labels`, labels only, in the stock item's Betrieb); a host copying itself gets
  `copy_configuration_for_host`, undone by `discard_configuration_copy`.
- **The fence around the role aftersales** (KAN-862; Anto, «record only»): a user who writes `record` configurations
  only never writes one Sales, Stock or Valuation holds (403 `configuration_held_by_another_host`,
  `services/record_writer_fence.py`, hosts handed in by `app/configuration_host_registry.py`), nor anything `build` (403
  `configuration_build_not_permitted`); the workshop's own host is never fenced. A Betrieb without Sales reads and writes
  neither those nor anything `build` (404 to every user who writes record configurations; Vehicle 360's tab 404 too).
- For a full writer the configuration PATCH does not check its host on the server — except the workshop's (KAN-916,
  ADR-250): on a configuration a workshop order or stay names it refuses an emptied plate and any VIN, whoever writes
  (`car_identity_kept_by_host`, `aftersales-car-before-vin.md`). On a bought stock car (it has a
  vehicle-mdm record) the overlay leaves `vin` out of its PATCH and hands a changed VIN to the host,
  which corrects it through Stock's «VIN korrigieren» (KAN-557; the stock item, the record and the
  configuration together, `inventory-vin-correction.md`); a pipeline car's VIN is still written by the PATCH (it wins at
  booking, KAN-575). A VIN edited away from the car by any other path is reported by Stock's nightly
  reconciliation.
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
