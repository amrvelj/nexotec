---
paths:
  - "app/inventory/services/stock_item_deletion.py"
  - "app/inventory/services/cancelled_trade_in.py"
  - "app/inventory/services/stock_item.py"
  - "app/inventory/services/reconciliation_targets.py"
  - "app/inventory/models/stock_item.py"
  - "app/inventory/api/stock_items.py"
  - "app/inventory/reconciliation.py"
  - "app/inventory/public.py"
  - "tests/architecture/test_stock_item_reads_say_deleted.py"
  - "tests/inventory/test_kan926_delete*.py"
  - "tests/cross_context/test_kan926_car_removed_from_stock.py"
  - "frontend/apps/dms/src/modules/stock/components/stockRowMenu.tsx"
  - "frontend/apps/dms/src/modules/stock/components/stock-detail/DeleteStockItemDialog.tsx"
  - "frontend/apps/dms/src/modules/stock/pages/StockDetailPage.delete.render.test.tsx"
---
<!-- Maintainer note. KAN-926, KAN-1694, KAN-1727; PRD-Stock FR-I-04, FR-I-02b; ADR-461. What Sales does with it: events-stock-sales.md. -->

# Deleting a stock car

- **«Löschen» takes out a pipeline car never bought and free, nothing else** (Anto, 2026-12-11: open offers do not
  stop it; an open contract does, the car is its own: KAN-1588): `DELETE /v1/inventory/stock-items/{id}` (`stock_items`, If-Match, 204; a second one is 404). The one rule is
  `stock_item_deletion.check_deletion`: left stock, bought now or ever (a stornoed car too), reserved, a trade-in whose
  contract is not cancelled, listed on any channel (a feed still showing it too), a purchase draft. The read's
  `deleteBlockedBy` is that rule for the row menu; the DELETE judges it again under the row lock (409, the first
  code as `details.reason`, all in `details.reasons`).
- **A booked amount is named, then no obstacle** (Anto, 2026-12-27, KAN-1727, option B): the read's `bookedOnDelete`
  holds costs, revenues and the number of lines; the dialog names them and sends that number as `bookedEntries`. Any
  other number is 409 `stock_item_delete_ledger`: the ledger books under the same lock, so no amount goes unseen. The
  lines stay, the audit row keeps the amounts, the event carries none (ADR-029). A role without prices cannot be told, so
  the dialog does not let it delete. Without a person (`entries_named` left out) a line keeps the car.
- **It is soft:** `deleted_at`, `deleted_by`, audited `deleted`, `inventory.stock_item.deleted` in the same transaction.
  The number is never given again; its VIN and configuration are free at once (the two partial unique indexes leave deleted
  rows out). The CHECK `ck_stock_item_deleted_is_a_free_pipeline_car` keeps a deleted row free: a new write path
  cannot buy, reserve or restock one.
- **Every statement that reads `StockItem` says whether it sees a deleted car** (ADR-461): `not_deleted()` in the same
  statement, or the function on one of the two lists of `test_stock_item_reads_say_deleted.py` with its count and reason.
  Never a session-wide filter (`do_orm_execute`, `with_loader_criteria`): it would hide the row from reconciliation and
  exports without a word. Raw SQL on the table is refused.
- **`delete_and_flush(db, item, actor_id, reason)` commits nothing and takes no user**: for a consumer.
- **A cancelled contract's trade-in car goes with it** (FR-I-02b; Anto, KAN-929 question 4; KAN-1694, ADR-487):
  `cancelled_trade_in.py`, called by Stock's `sales.contract.cancelled` consumer alone, as it records the cancellation
  of the contract's newest life, under the contract's lock. The same rule decides; no user, the audit row names the
  contract. A car with a blocker stays, unchanged: a listed one too (decided 27.12.2026), deleted by hand once its adverts are
  withdrawn, and one with a ledger line once the amount was named (KAN-1727). Its «Verlauf» says «Vertrag … storniert, Fahrzeug bleibt im Lager» with the reasons (audited
  `origin_contract_cancelled`), and `inventory.stock_item.origin_contract_cancelled` states it (the data-quality fact; no
  consumer yet). A second delivery and the KAN-166 backfill settle no car.
- **On screen:** «Löschen» is the row menu's last entry, disabled with the first blocker's words, hidden without
  `stock_items`; `DeleteStockItemDialog` asks once and counts a 404 as done. The address of a deleted car says «Fahrzeug
  nicht im Lager» and leads to the list.
