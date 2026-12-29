---
paths:
  - "app/inventory/services/margin.py"
  - "app/inventory/services/purchase.py"
  - "app/inventory/services/pricing.py"
  - "app/inventory/services/price_rules.py"
  - "app/inventory/services/ledger.py"
  - "app/inventory/services/stock_grid.py"
  - "app/inventory/services/stock_list.py"
  - "app/inventory/services/stock_item.py"
  - "app/inventory/models/stock_item*.py"
  - "app/inventory/schemas/stock_item.py"
  - "app/inventory/schemas/purchase.py"
  - "app/inventory/api/stock_item*.py"
  - "app/inventory/public.py"
  - "app/inventory/services/stock_history.py"
  - "app/inventory/schemas/stock_history.py"
  - "app/inventory/services/stock_item_audit.py"
  - "app/inventory/services/reconciliation_targets.py"
  - "alembic/versions/inventory/**"
  - "tests/inventory/test_inventory_group_listing.py"
  - "app/sales/services/deal_margin.py"
  - "tests/inventory/test_inventory_purchase*.py"
  - "tests/inventory/test_kan1265_*.py"
  - "tests/inventory/test_kan1322_*.py"
  - "tests/inventory/test_kan920_*.py"
  - "frontend/apps/dms/src/modules/stock/pricePlausibility.ts"
  - "frontend/apps/dms/src/modules/stock/components/stock-detail/**"
---
<!-- Maintainer note. Split out of inventory.md by KAN-1662 (2026-12-29), which was full; the rulings
are unchanged. ADR-057, ADR-254, ADR-291 (8), ADR-433. -->

# Stock: money on the car

- **Fiktiver Vorsteuerabzug** (Art. 28a MWSTG) is recorded at purchase booking
  (`services/purchase.py::record_purchase`) from the purchase price and the dealership's `vat_rate`,
  apart from landed cost, overridable (audited); no rate, no booking (KAN-1693). Stock owns it.
- **Landed cost is Wagenbuch lines** (ADR-254, KAN-920): no landed-cost figure stored on the stock item.
  The purchase's «Nebenkosten» (`additionalCosts`) book an automatic `landed_cost` line with
  the booking (key `purchase:…`, reversed by its storno); any other is booked by hand.
- **One margin formula, `services/margin.py`** (KAN-1327; Anto, 24.12.2026; ADR-291 (8), ADR-433), for Stock and,
  through `inventory.public`, Sales: the sale price incl. MWST − the cost basis, in percent of that price. The cost basis is
  what was paid incl. VAT: the purchase price (from a VAT-charging supplier with its VAT at the Betrieb's `vat_rate`; no rate:
  no cost basis) + every `landed_cost` line as booked; the fiktiver Vorsteuerabzug never lowers it. Its SQL twin
  (`grid_margin_expression`, KAN-1322) serves the grid's «Marge», bound per request to that rate.
- **Prices** (Anto, KAN-920): the server refuses only a price at or below zero (422
  `price_not_positive`, naming the field). Plausibility — more than 3× or less than ⅓ of the list or
  purchase price, with neither outside CHF 500 – 1'000'000 — and a reserved car's price change are
  asked on screen (`pricePlausibility.ts`, `usePriceConfirmation`), never refused.
  **There is no `vatTreatment`** (ADR-057; `test_no_vat_treatment_field.py`,
  `test_inventory_purchase.py`).
