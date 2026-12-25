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
  - "frontend/apps/dms/src/modules/vehicle/components/configurator/ConfigurationPaidExtras*"
  - "frontend/apps/dms/src/modules/sales/pages/OfferWorkspace.configuration*"
  - "frontend/apps/dms/src/modules/stock/**/*onfigurat*"
  - "frontend/apps/dms/src/modules/stock/components/AddToPipeline*"
  - "frontend/apps/dms/src/**/DealWorkspaceContainers.tsx"
---
<!-- Maintainer note. PRD-Configurator v1.4 (the host/mode matrix), ADR-083. Moved out of
vehicle-configurator.md by KAN-615 (2026-11-13). Last verified against main@e3ef324 (2026-12-21). -->

# Configurator hosts and modes (PRD v1.4, + the pending contract of ADR-083)

- Stock → add to pipeline: both (`build` factory order, `record` bought in) · Stock → «Konfiguration
  zuordnen» (no configuration yet): both, `record` first, VIN prefilled · Stock → «Konfiguration
  bearbeiten» on every item with one that no contract reserves: its own mode only, its PATCH the only
  write (a reserved item shows «Vertrag bearbeiten» disabled: a signed contract is frozen) · Offer
  and pending contract → new configuration: `build` only; → trade-in: `record`, via the valuation
  path · Valuation → `record` only · Aftersales → order without VIN: `record` only
  (`vehicle-configurator-record-writers.md`).
- The entity supports both modes; **the host decides** — never bake a mode switch into the offer
  overlay. Each host enforces it at its API (422 `configuration_mode_not_allowed`) and the overlay
  takes `allowedModes`.
- Hosts read only through `vehicle.public.get_configuration_for_host` (Stock's label refresh through
  `get_configuration_labels`, labels only, in the stock item's Betrieb); a host copying itself gets
  `copy_configuration_for_host`, undone by `discard_configuration_copy`.
- For a full writer the configuration PATCH does not check its host on the server, except the workshop's (KAN-916,
  ADR-250; `vehicle-configurator-record-writers.md`) and Stock's: brand and model stay (KAN-955). A bought stock car's VIN is
  corrected through Stock's «VIN korrigieren», never by the PATCH (`inventory-vin-correction.md`).
- **One card shows a configuration** (KAN-10, `configurationHosts.test.ts`): every host renders `HostConfigurationCard`.
  The one other drawing is `ConfigurationPaidExtras` (KAN-1265 PR 9b, ADR-417): the read's `priceLines`, what a `build`
  configuration costs on top of its variant by the rule a host's snapshot itemises (`configuration_host.price_lines`),
  a list the host puts in a card of its own — also in the stock purchase's «Konfiguration prüfen» (KAN-1265 PR 11), which
  adds the exterior colour when no price line carries it and names the options a save added or dropped, never a card.
