---
paths:
  - "app/inventory/services/commercial_change.py"
  - "app/inventory/services/ledger.py"
  - "app/inventory/services/sales_contract.py"
  - "app/inventory/models/sales_contract.py"
  - "app/inventory/services/reservation_sweep.py"
  - "app/inventory/services/purchase.py"
  - "app/inventory/services/stock_item.py"
  - "app/inventory/services/pricing.py"
  - "app/inventory/services/configuration_label.py"
  - "app/inventory/consumers.py"
  - "app/inventory/reconciliation.py"
  - "app/sales/services/vehicle_change.py"
  - "app/sales/services/deal_margin.py"
  - "app/sales/consumers.py"
  - "app/sales/reconciliation.py"
  - "app/vehicle/services/stock_holding.py"
  - "app/vehicle/models/stock_holding.py"
  - "app/vehicle/consumers.py"
  - "app/vehicle/reconciliation.py"
  - "scripts/backfill_vehicle_stock_holding.py"
  - "app/inventory/services/valuation.py"
  - "app/inventory/public.py"
  - "tests/inventory/test_inventory_valuation_ref.py"
  - "tests/vehicle/test_vehicle_stock_holding.py"
  - "scripts/backfill_vehicle_changed_flags.py"
  - "scripts/backfill_inventory_sales_contract_projection.py"
  - "tests/sales/test_sales_vehicle_changed_in_stock.py"
  - "tests/cross_context/test_kan926_car_removed_from_stock.py"
  - "tests/inventory/test_inventory_sales_contract_projection.py"
  - "tests/sales_contract_projection_support.py"
  - "frontend/apps/dms/src/modules/sales/components/deal-workspace/InventoryChangedBanner*"
  - "frontend/apps/dms/src/modules/sales/pages/SalesListPage.inventoryChanged.render.test.tsx"
  - "frontend/apps/dms/src/modules/sales/pages/dealVehicleRemoved.render.test.tsx"
---
<!-- Maintainer note. ADR-115, ADR-131, ADR-145. Moved out of events.md by KAN-615 (2026-11-13).
Last verified against main@e3ef324 (2026-12-21). -->

# Stock ↔ Sales fact flows

- **«Fahrzeug im Lager geändert»** (ADR-115): Stock publishes
  `inventory.stock_item.commercial_changed` in the write's transaction (state read before,
  `publish_if_changed` after) when list or effective price, the option set, colour, odometer or
  the configuration label change — PATCH, pricing dialog, «Konfiguration zuordnen», an edit of the
  car's configuration (consumer, nightly refresh; KAN-1310; a second contract's reuse of the car, KAN-955), and a purchase whose take-over km changes the car's (KAN-1265 PR 12, ADR-432); never a storno. `sales.stock_item_commercial_changed` flags draft and
  open offers and pending contracts frozen before the change (audit row, deal row, **no version
  bump**; a contract from a flagged offer takes the flag). Refresh re-freezes with `force=True`,
  keeping the seller's line edits; dismiss keeps the accepted prices; both need an editable deal
  and a flag. Reconciliation reports an open deal whose frozen (or accepted) price differs,
  unflagged. Stock consumes it too: `inventory.marketplace_transmission_on_commercial_changed` re-sends
  the AS24 feed of every channel the car is published on (KAN-957, ADR-297), after the window (KAN-1032, ADR-307). A **reopened offer** missed the facts while cancelled: it reads
  `inventory.public.commercial_changes_since` (Stock's own facts after the freeze or «Ignorieren»)
  and is flagged with those fields, plus a price that differs without one (KAN-928).
  Those `commercial_changed` outbox rows are history: a prune must keep them (ADR-271;
  tripwire `tests/architecture/test_commercial_change_history_is_kept.py`).
- **«Fahrzeug nicht mehr im Lager»** (Anto, 2026-12-11; KAN-926, ADR-461): on `inventory.stock_item.deleted`,
  `sales.stock_item_deleted` stamps `vehicle_removed_from_stock_at` on every draft and open offer and pending contract on the
  car (audit row, deal row, **no version bump**). A column of its own, not a vehicle-changed
  field: nothing to refresh from or ignore, only another car clears it. The screens show it instead of «geändert», and the
  stock number is no link. A flagged contract's confirmation is 409 `vehicle_removed_from_stock` before its valuation is
  consumed (Stock's reservation refuses it too). A reopened offer asks `inventory.public.stock_item_deleted_at`; a copied
  one starts without the car. Sending a stamped offer is not refused. A contract holds its car (KAN-1588): none is made from a
  stamped offer or reopened on a deleted car (the same 409), and only one from before the rule can carry the stamp.
- **What the car cost** (KAN-1067, ADR-434): Stock states `inventory.stock_item.cost_changed` with every booked
  `landed_cost` (`ledger.record_cost`), the car and no amount (ADR-029). On it, on `purchased` and on `storno`, Sales
  re-reads the cost through `inventory.public` for the deals that follow it (`sales-pricing.md`).
- **Stock's projection of Sales' contracts** (ADR-145; ADR-131: Stock imports nothing from
  Sales): `inventory_sales_contract`, fed by `sales.contract.created` / `.vehicle_changed` / `.confirmed` /
  `.invoice_requested` / `.cancelled` / `.reopened` — an order-free merge (status only rises,
  cancelled is final) **within one life of the contract**: a reopen (KAN-928, ADR-347) starts a
  new one, every fact carries `reopenCount`, and the merge compares (reopen count, rank); Stock's
  cancellation record (`inventory_cancelled_contract.reopen_count`) and «Einkauf stornieren»'s
  in-flight request compare it too; a cancellation of an earlier life arriving late is recorded
  and releases or deletes nothing (`newest_life`: outbox facts, then the projection), and the orphan sweep
  keeps a car whose contract has a later life in the outbox than the projection holds. The car a contract names
  (KAN-1587, ADR-420) is what the newest `created` or `vehicle_changed` with the key `stockItemId` says, by `occurred_at` (never `confirmed`: null for a manual configuration); until one does it is unknown,
  never «none». The orphan sweep and «Einkauf stornieren» read it **plus the facts the consumer has not
  applied** (no processed-event row and not published, or published before the consumers existed
  until a backfill run is recorded in `inventory_sales_contract_backfill`): an unapplied fact
  keeps the car reserved and refuses the storno. **Read the outbox first, then the projection** —
  the reverse lets a fact applied between the two escape both. Reconciliation reports a row
  differing from its contract (unchanged for an hour), a contract over an hour old with no row,
  and a row naming no contract or Betrieb.
- **`sales.contract.vehicle_changed`** (ADR-420): a pending contract's stock car set, changed or removed. The contract's envelope
  (`contractId`, `contractNumber`, `reopenCount`), `previousStockItemId`, `stockItemId`; either may be null; ids only.
- **Vehicle's projection of the records a Betrieb holds in stock** (KAN-667, ADR-160; ADR-131: no call
  into Stock): `vehicle_stock_holding` (vehicle migration `01f4dda679ea`), fed by
  `inventory.pipeline_vehicle.vin_assigned` (with `stockNumber`) and `inventory.stock_item.sold`
  (`vehicle.stock_holding_on_*`, `vehicle/services/stock_holding.py`; `vin_assigned` also feeds
  `vehicle.record_on_stock_purchase`, KAN-949, ADR-325, `vehicle-stock-purchase.md`); a set-once, order-free merge (a vehicle merge re-points `vehicle_id`, KAN-524); a
  storno keeps the hold. The identity PATCH and the detail read count it plus unapplied `vin_assigned`
  facts (outbox first), on the record and every record merged into it (KAN-706). Inventory reports a stock
  item naming a merged record an hour after the merge. Reconciliation reports a differing row, a held item missing, dangling references.
- **One envelope per aggregate** (ADR-253, KAN-926): every `inventory.stock_item.*` payload carries `stockItemId` and `stockNumber`, built only by `services/stock_item_events.py::stock_item_event` (`tests/cross_context/test_kan926_event_envelope.py` refuses another constructor); `reserved` and `released` both carry `reservationId` and `contractId`; every `sales.contract.*` payload carries `contractId`, `contractNumber` and (KAN-928) `reopenCount` (`services/contract_events.py::contract_envelope`), `created`, `confirmed` and `invoice_requested` also `stockItemId` and `stockNumber`. Additive only: consumers never require the new keys (older rows lack them).
- **Stock's `valuationRef`** (ADR-074) is set by inventory's own `sales.contract.confirmed`
  consumer when it creates the pipeline item, read through `valuation.public` in the same
  transaction — Sales never writes it (`inventory.public.set_valuation_ref` has no production
  caller). The event's `tradeIn` block names the valuation by id, never its figure; Stock takes the
  figure from the valuation (`pricingSnapshot.tradeInValue` is the deal's credit, ignored by Stock).
