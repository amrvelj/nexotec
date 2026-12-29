---
paths:
  - "app/inventory/services/reservation*.py"
  - "app/inventory/services/pipeline.py"
  - "app/inventory/api/reservations.py"
  - "app/inventory/schemas/reservation.py"
  - "app/inventory/models/cancelled_contract.py"
  - "app/inventory/consumers.py"
  - "app/inventory/daily_jobs.py"
  - "scripts/backfill_manual_configuration_reservations.py"
  - "tests/inventory/test_inventory_reservation*.py"
  - "tests/inventory/test_inventory_manual_*.py"
  - "tests/inventory/test_inventory_pipeline_consumer.py"
  - "tests/sales/test_sales_lifecycle_reservation.py"
---
<!-- Maintainer note. PRD-Stock K-12, FR-I-11; ADR-047 (Pattern B). Moved out of inventory.md by
KAN-615 (2026-11-13). Last verified against main@e3ef324 (2026-12-21). -->

# Reservations

- **A manual configuration's pipeline item is created reserved for its contract** (K-12, FR-I-11),
  in the consumer transaction that creates it; a trade-in's is not. Stock releases it on
  `sales.contract.cancelled` (matching `reserved_by_contract_id`) and records the cancellation in
  `inventory_cancelled_contract` (the contract number as rule 2's label), so a confirmation
  delivered after it creates the item unreserved — per life of the contract (KAN-928, ADR-347:
  a confirmation of a later `reopenCount` is not cancelled by the record, and a late cancellation
  of an earlier life is recorded and releases nothing). Such a confirmation creates no trade-in item at all, and the
  cancellation deletes the one that exists (KAN-1694, `inventory-deletion.md`). Both consumers take a per-contract
  advisory lock first, a trade-in alone included, so two workers cannot interleave them. Reconciliation checks the record's `contract_id`
  and `tenant_id`.
- **A stock car's reservation is Sales' synchronous call** (ADR-047 Pattern B):
  `reserve_for_contract` and `release`. `reserve_for_contract` is idempotent by (item, contract):
  the contract's live reservation if it holds one, a fresh one if the item is free (a compensation
  released the first), else 409. `reserve` and `reserve_for_contract` refuse a car that has left
  stock (409 `vehicle_left_stock`) or was deleted (409 `vehicle_removed_from_stock`, KAN-926), after the same-contract replay.
  A car another contract holds is 409 `vehicle_reserved` with `reservedByContractId` and `reservedByContractNumber` (Stock's copy, else the outbox's; may be null; KAN-1587). Each compensating release is
  keyed per reservation.
- **The nightly orphan sweep** `inventory.orphaned_reservations.release`, after `reconciliation.run_all`, frees a car only
  when its contract is cancelled (per life, KAN-928), or, after an hour (Sales commits the reservation before the
  contract), missing or pending on another car or none (ADR-420). A signed contract keeps all it holds, a car it no longer
  names too. Status and named car are Stock's contract projection's: a fact not yet applied, or a car never stated, keeps
  the car (`events-stock-sales.md`). A failed release logs ERROR, retried next night.
- **The HTTP reserve and release endpoints** sit on the matrix's «Stock reservation» row — no user
  write, so only platform staff — and are `IdempotentRoute`s: the route holds the client's
  optional key and calls `reserve_without_key()`/`release_without_key()`, so a replay returns the
  stored response for as long as the HTTP record lives (at least 24 h). `reserve_for_contract()`
  and `release()` require their caller's key and keep their own records, never purged, for Sales and
  the orphan sweep; `reserve()` has no caller outside inventory.
- **A retried confirmation cannot lose its car to the orphan sweep** (KAN-1062, ADR-313):
  `reserve_for_contract`'s replay touches the item's `updated_at` (the sweep's one-hour margin; no
  version bump), and the sweep's release locks the item and judges the reservation again on what is
  committed then (`reservation_sweep._verdict_under_lock`: outbox, projection, `updated_at`).
- **`scripts/backfill_manual_configuration_reservations.py`** repairs items created unreserved and
  cancellations not recorded before this: it learns which contracts are cancelled from the
  `sales.contract.cancelled` events in the outbox, never from Sales' tables — only a cancellation
  of the contract's newest life counts (KAN-928); a contract confirmed
  and never cancelled (invoiced included, even once its car left stock) gets its item reserved
  through `reserve_and_flush`; an item held by another contract, or one Stock released before, is
  reported, never overwritten. It publishes what the production path publishes (`migrations.md`).
