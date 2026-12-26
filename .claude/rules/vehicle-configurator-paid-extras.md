---
paths:
  - "frontend/apps/dms/src/modules/vehicle/components/configurator/ConfigurationPaidExtras*"
  - "frontend/apps/dms/src/modules/vehicle/components/configurator/configurationHosts.test.ts"
  - "frontend/apps/dms/src/modules/vehicle/paidExtras.ts"
  - "frontend/apps/dms/src/modules/stock/components/stock-detail/PurchaseConfigurationPart*"
  - "frontend/apps/dms/src/modules/stock/components/stock-detail/DetailsTab*"
  - "frontend/apps/dms/src/modules/stock/pages/StockDetailPage.purchaseInPlace*"
  - "app/vehicle/services/configuration_host.py"
  - "app/vehicle/api/configuration.py"
---
<!-- Maintainer note. ADR-417. Split out of vehicle-configurator-hosts.md by KAN-1601: only Stock's page draws it.
Last verified against main@29d1b5e (2026-12-25). -->

# A configuration's paid extras

- **Beside the one card** (`HostConfigurationCard`, `vehicle-configurator-hosts.md`) there is one other drawing of a configuration:
  `ConfigurationPaidExtras` (KAN-1265 PR 9b, ADR-417): the read's `priceLines`, what a `build`
  configuration costs on top of its variant by the rule a host's snapshot itemises (`configuration_host.price_lines`),
  a list the host puts in a card of its own — also in the stock purchase's «Konfiguration prüfen» (KAN-1265 PR 11), which
  adds the exterior colour when no price line carries it and names the options a save added or dropped, never a card.
