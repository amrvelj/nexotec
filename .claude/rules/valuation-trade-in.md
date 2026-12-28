---
paths:
  - "app/sales/services/trade_in.py"
  - "app/sales/services/trade_in_seller.py"
  - "app/sales/services/contract.py"
  - "app/sales/services/contract_compensation.py"
  - "app/sales/services/contract_reopen.py"
  - "app/sales/services/valuation_carry.py"
  - "app/valuation/services/contract_carry.py"
  - "app/valuation/public.py"
  - "app/valuation/services/valuation.py"
  - "app/valuation/api/**"
  - "app/inventory/services/pipeline.py"
  - "app/inventory/services/valuation.py"
  - "app/inventory/schemas/valuation.py"
  - "tests/sales/test_sales_trade_in*.py"
  - "tests/cross_context/test_kan189_trade_in_without_register.py"
  - "tests/valuation/test_valuation_contract_carry.py"
  - "tests/inventory/test_inventory_valuation_ref.py"
  - "frontend/apps/dms/src/modules/sales/components/deal-workspace/DealWorkspaceContainers.tsx"
  - "frontend/apps/dms/src/modules/stock/components/stock-detail/EvaluationTab*"
  - "frontend/apps/dms/src/modules/sales/pages/OfferWorkspace.tradeIn*"
  - "tests/cross_context/test_kan928_*.py"
  - "tests/valuation/test_kan928_*.py"
  - "tests/valuation/test_kan970_*.py"
---
<!-- Maintainer note. ADR-047, ADR-066, ADR-070, ADR-074; FR-S-08. Moved out of valuation.md by
KAN-615. Last verified against main@e3ef324 (2026-12-21). -->

# A valuation as a trade-in

- **A trade-in is a car** (Anto, KAN-574): a valuation naming neither a VIN nor a chassis number is
  refused — 422 `trade_in_valuation_names_no_car` at attach, nothing written — and never
  offered by `set_trade_in`'s FR-S-08 auto-attach.
- **A pre-1981 chassis number** (Anto, KAN-746 A) is taken only with a configuration carrying that
  number and a first registration before 1981 (Stock buys it so): at attach the valuation's own, in
  `set_trade_in` the offered valuation's else the deal's — else 422
  `trade_in_chassis_number_requires_configuration`, nothing written. The auto-attach offers such a
  valuation only with its configuration; a chassis number never finds a vehicle-mdm record.
- A valuation made **without a configuration** brings its car to a deal that names no trade-in car
  yet — its VIN, linked record and «Make Model Trim», or the VIN as the label without make or model
  (`sales/services/trade_in.py::_attach`); the confirmation publishes the label and Stock names the
  pipeline item by it. A deal that already names its car keeps it, and a valuation of another car (no common
  configuration, record or VIN) is refused there: 409 `trade_in_valuation_other_car`, nothing written (KAN-1786).
- **A VIN trade-in creates no vehicle-mdm record** (ADR-070, FR-S-08 amended): `set_trade_in` keeps
  `trade_in_vin`, only links the record vehicle-mdm holds, allocates no owner/keeper party (the car
  is on the contact's Vehicles tab once bought, `contact-vehicle-party.md`), and finds an existing valid
  valuation by the linked record, else by VIN (compared normalised). It counts as a trade-in
  (`priced_deal.has_trade_in`), so it becomes a pipeline item whose purchase booking creates the
  record (ADR-103).
- **Valuation answers from its own `valuation_contract_carry` rows, never by asking Sales**
  (ADR-131): Sales' calls write them (`sales/services/valuation_carry.py`) — pending before a
  contract starting to carry it commits, and again when a contract cancelled before signing is
  reopened (`contract_reopen.py`, KAN-928, ADR-347), signed after signing, released after a pending cancel, a
  replacement or a removal; signed is final (ADR-066).
- **Without a valuation** the deal keeps the final offer typed for the car (`finalOffer`, KAN-1331), no
  other figure; another car drops the one before's.
- Confirmation and the signing's buyer hand-over: `valuation-trade-in-contract.md`.
- **Stock's `valuationRef`** (ADR-074): Stock's own consumer writes it, never Sales (`events-stock-sales.md`).
- **Nightly reconciliation of trade-ins** (reports, never repairs): `valuation-trade-in-reconciliation.md`.
- A manual figure is marked manual wherever it renders (`valuation.md`).
