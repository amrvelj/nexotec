---
paths:
  - "app/inventory/**"
  - "app/integration/adapters/autoscout24.py"
  - "app/integration/adapters/marketplace_base.py"
  - "scripts/backfill_manual_configuration_reservations.py"
  - "alembic/versions/inventory/**"
  - "tests/inventory/test_inventory_*.py"
  - "tests/inventory/test_kan513_one_configuration_one_stock_item.py"
  - "tests/inventory/test_kan461_*.py"
  - "tests/inventory/test_kan718_*.py"
  - "tests/inventory/test_kan735_*.py"
  - "tests/reporting/test_kan225_public_stock_projection.py"
  - "tests/integration/test_integration_autoscout24_adapter.py"
  - "tests/stock_support.py"
  - "tests/inventory/test_kan9*.py"
  - "tests/cross_context/test_kan925_*.py"
  - "frontend/apps/dms/src/modules/stock/pricePlausibility.ts"
  - "frontend/apps/dms/src/modules/stock/components/stock-detail/usePriceConfirmation.tsx"
---
<!-- Maintainer note. PRD-Stock; ADR-045/049/052/054/055/057/062/070/074/087/103/116/117/174/179.
KAN-615 (2026-11-13) cut it to the invariants: purchase/storno, reservations, VINs and screens
have their own inventory-*.md. Last verified against main@e3ef324 (2026-12-21). -->

# Stock and inventory

## The car's way onto stock
- **ADR-045 — pre-VIN vehicles are pipeline stock items here, never vehicle-mdm records.** A Sales
  manual configuration and a trade-in on a confirmed contract land here as pipeline items;
  promotion on VIN arrival is FR-V-04 (`services/pipeline.py::promote_and_flush`).
- **ADR-103 — purchase booking puts a car on stock:** configuration → pipeline → purchase →
  contract → invoice. A pipeline item is never bought without its VIN (FR-I-02b's «purchase first,
  VIN later» is gone); the booking promotes it before the purchase facts, in one
  transaction, so `inventory.stock_item.purchased` is published at once. Offer and contract are
  possible at every phase; invoicing is gated on the purchase. Booking and storno:
  `inventory-purchase.md`; VINs: `inventory-vin-correction.md`.
- **ADR-116 — a create never puts a car on stock:** every create lands as `pipeline`, a VIN sent
  with it included — stored, checked, and **nothing written to vehicle-mdm** (a car not yet bought
  has no record). A test needing a car in stock unbought uses `tests/stock_support.py`.
- **Every stock vehicle a user adds enters through the configurator** (Anto, KAN-463; FR-C-13): the create
  endpoint requires `configurationId` (the FR-I-02/02b consumers build their own create), and the
  configuration names **brand and model**, the variant optional (Anto, KAN-955; 422
  `configuration_needs_brand_and_model`, at «Konfiguration zuordnen» and on emptying them later too);
  `src/architecture/stock-intake-is-the-configurator.test.ts` lets only the configurator intake name
  the create path. An older item without one is repaired with «Konfiguration zuordnen». A configuration never writes vehicle-mdm (ADR-070).
- **One configuration, one stock item** (FR-C-11): create and attach refuse a configuration another
  item of the Betrieb holds (409 `configuration_held_by_stock_item`), under a per-(tenant,
  configuration) advisory lock; a partial unique index backs it for every writer. A second contract
  on the same offer reuses the free ordered car, else gets a configuration copy (Anto, KAN-513;
  `test_kan513_one_configuration_one_stock_item.py`). **Trap:** a reused car's `purchased`/`storno`
  name its first contract (`pipeline_ref`); `inventory.stock_item.reassigned` names the new one.
- An item a contract's confirmation creates names that contract on `inventory.stock_item.added`
  (`originContractId`, `originRole`); `added` carries `configurationId` when the item has one, and
  «Konfiguration zuordnen» publishes `inventory.stock_item.configuration_attached`, so Vehicle keeps
  the configuration (`referenced_configuration_ids` counts every stock item, whatever its lifecycle).

## Two axes, two views
- **ADR-054 — lifecycle and reservation are two independent axes**: `lifecycleStatus` (`pipeline` |
  `in_stock` | `storno_pending`) and `reservationState` (`none` | `reserved`). `sold` is not a value
  — an invoiced car has left stock (`left_stock_at`, FR-I-12). Nothing sets it today:
  `invoicing_gate.py::apply_finance_invoice_issued` has no caller until Finance issues invoices
  (WP-9), so `request_invoice` leaves the car in stock. `storno_pending` is set by nothing.
- **ADR-055 — group-readable stock is its own enumerated projection** (`StockItemGroupRead`), never
  the tenant grid with columns removed; `test_inventory_group_listing.py` asserts by name that
  prices, landed cost, notional input tax, purchase, supplier, invoicing and valuation fields are
  absent (`listPrice` is deliberately present). The dealership filter narrows the group's own roster
  only — an id outside it matches nothing, no 403/404. The group's Betriebe and labels are
  platform's answer (`list_group_read_dealerships`, ADR-107), never a join.
- **ADR-049** — full commercial visibility in the dealership by default, the technician aside
  (KAN-869): a role reading Bestand «ohne Preise» gets each `STOCK_FIGURE` as null, a `MARGIN_FIGURE` only with
  Verkauf «ohne Preise» too and a `VALUATION_FIGURE` only with Verkauf and Bewertungen too (the looser setting
  decides; ADR-370, `platform-read-access.md`); **ADR-029** at the group boundary.
- **Licensed with `sales`** (D-A-04): every inventory router carries the gate (404, before any
  role check; `test_sales_routers_carry_entitlement_gate.py`), then Bestand's read setting
  (`require_module_read(ReadModule.STOCK)`, 403 for a role it closes, writes too; ADR-348). Every write checks `require_write` on
  its own matrix row (`stock_items`, `stock_acquisition`, `stock_condition`,
  `stock_vin_correction`, `marketplace_publishing`, `stock_reservation`; `test_inventory_write_capabilities.py`), so
  widening one opens no other.

## Facts other contexts read
- **ADR-052 — `is_invoiceable` is Stock's fact**, replicated to Sales through
  `inventory.stock_item.purchased` (once per booking — twice for a car bought, stornoed and bought
  again); Sales never asks on the invoicing path (`sales-contracts.md`). Reservation needs no purchase
  (K-12); invoicing does. For a trade-in the event (and the storno) carries the contract's contact
  and signature, which the contact context uses (`contact-vehicle-party.md`).
- **A configured car is named by its configuration** (ADR-117 (2)): its `vehicle_label` **is** the
  configuration's label, `exterior_colour` its colour, `body_style` its canonical code (ADR-439,
  `services/configuration_facts.py`) — at every create (never the signed event's name; KAN-955), a second
  contract's reuse, «Konfiguration zuordnen» (audited), `configuration.updated` (`inventory.configuration_on_updated`)
  and nightly (`inventory.configuration_labels`, the backstop). A PATCH may resend a value, never another
  (422 `…_follows_configuration`); a car without one, or a colour or body it does not name, keeps its own
  editable text. On staging (no worker) a stale copy waits for the drain. Open offers learn a new label or colour
  through ADR-115 (`events-stock-sales.md`), a published listing a new body through `listing_changed`; a first
  colour filled in at night or at a reuse is no change of the car.
- **ADR-074** — a trade-in's `valuationRef` is written by Stock's own consumer
  (`valuation-trade-in.md`).
- **Fiktiver Vorsteuerabzug** (Art. 28a MWSTG) is recorded at purchase booking
  (`services/purchase.py::record_purchase`) from the purchase price and the dealership's `vat_rate`,
  independent of landed cost, overridable (audited). Stock owns it; Sales never reads it.
- **Landed cost is Wagenbuch lines** (ADR-254, KAN-920): no landed-cost figure on the stock item.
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

## Reservations, the sweep, numbers
- A manual configuration's pipeline item is created reserved for its contract; a stock car's
  reservation is Sales' synchronous call (ADR-047 Pattern B): `inventory-reservation.md`.
- **The nightly orphan sweep frees a car whose contract is not signed** (Anto):
  `inventory.orphaned_reservations.release`, registered after `reconciliation.run_all`, releases a
  reservation whose contract is cancelled (per life, KAN-928), missing or pending (confirmed and invoiced keep it);
  a pending contract's reservation from the last hour waits (a confirmation commits the reservation
  before the contract). Statuses are Stock's contract projection's — a contract with a fact not
  yet applied keeps its car (`events-stock-sales.md`). A failed release logs
  ERROR, retried next night.
- **The ageing alert** (FR-I-14, ADR-440): the nightly `inventory.ageing_alerts` (`services/ageing_alert.py`) states
  `inventory.stock_item.ageing_threshold_crossed` once per threshold of the Betrieb (`ageing_alert_thresholds`, default
  30/60/90; `get_ageing_alert_thresholds`); platform tells the managers. Reserved cars wait (KAN-1671). `ageing_checked_days` is its
  memory, no change of the car. The colour cue stays fixed (0–60/61–120/121+).
- **Marketplaces and the website** (AutoScout24, the feed, the website, which car may be listed): `inventory-publishing.md`.
- **Every persisted `stock_item` field is a grid column or excluded with its reason**
  (`services/stock_grid.py`, ADR-179; `test_kan461_stock_grid.py` fails on a new one). «Standort» is a three-column copy of platform's location
  (`services/location_labels.py`, KAN-739).
- **The used car's facts live on `stock_item`** (KAN-1263; Anto, 22.12.2026): `last_mfk_date` (never in the
  future, 422), `previous_owner_count` (0–99), `service_book_complete` (null = unknown), `internal_note`.
  Dealership-private (not in `StockItemGroupRead`), and they go nowhere outside the Betrieb — no event, listing,
  website or marketplace — until ruled; on the Stock list they are columns hidden by default (KAN-1205). The screens show the first three for an
  Occasion only (`used`; Anto, 23.12.2026), the note for every car; the server stores them whatever the condition.
- **A car the Betrieb holds is never taken in twice** (KAN-1263; Anto's ruling 5): held = any item not out
  of stock (`left_stock_at IS NULL`), pipeline or bought. `GET …/stock-items/held` (`services/stock_holding.py`)
  names it by a **whole** VIN (the item's, its record's, or only its configuration's), Stammnummer, current plate
  or `vehicleId`; not held, partial or another Betrieb's is 200 with an empty list. The create checks the VIN
  whatever is sent — without `vin`, its configuration's ISO VIN, under a per-(tenant, VIN) lock; checked, not stored.
- Stock numbers come from the Betrieb's `stock_number` range in the caller's transaction
  (`services/stock_number.py`, ADR-443).
