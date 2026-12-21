---
paths:
  - "app/parts/models/purchase.py"
  - "app/parts/services/purchase*.py"
  - "app/parts/services/supplier_references.py"
  - "app/parts/services/without_order.py"
  - "tests/parts/purchase_support.py"
  - "tests/parts/test_kan1006_*.py"
  - "tests/parts/tally/purchases.py"
  - "tests/parts/tally/money.py"
  - "alembic/versions/parts/6f14c6c111ef_*.py"
  - "app/parts/api/without_order.py"
  - "app/parts/schemas/without_order.py"
  - "alembic/versions/parts/9d4f1b7e2c63_*.py"
  - "frontend/apps/dms/src/modules/parts/pages/WithoutOrderListPage*"
  - "frontend/apps/dms/src/modules/parts/components/WriteOffDialog*"
  - "frontend/apps/dms/src/modules/parts/components/withoutOrderRowMenu.tsx"
---
<!-- Maintainer note. KAN-1006 PR-1 (2026-12-12): ADR-356 under ADR-259, ADR-273, ADR-274 (6),
ADR-275, ADR-277. Split from parts.md for its budget; the slice page's sections 3.5, 3.6, 3.11, 6
are binding. Last verified against main@e3ef324 (2026-12-21). -->

# A part bought for an order (Parts' side)

`parts_purchase_order` (numbered from
  Platform's range «Teilebestellung», TB-…) → `_line` (article, quantity, net price, deposit,
  expected date) → `parts_purchase_share` per purpose (`parts_purpose`: the order's opaque line
  reference, order number, car; `last_sequence`), the surplus of an arrival in
  `parts_part_without_order`, every order/arrival/take-back/new date in the append-only
  `parts_purchase_movement` (value exact at seven decimals; no price = «cost unknown», never 0).
  **The list «Teile ohne Auftrag» (T11, KAN-1006 PR-2; `services/without_order.py`, API
  `…/parts/without-order` behind `aftersales`, matrix row `parts`: read the desk, the parts store, the
  auditor; write — «Abschreiben» — the role Parts and the manager, ruling 193):** pieces leave a row
  as journal movements naming it (`part_without_order_id`), at the arrival's unit value —
  `written_off` (numbered from Platform's range «Abschreibung», `PARTS_WRITE_OFF`, with a reason from
  the Betrieb's write-off list, typed only while it is empty, ruling 202; a reason a write-off names
  is not deleted) and `taken_from_list` (`parts.public.assign_to_purpose`, a call of the order:
  purpose + sequence, article and location checked, a share ordered = arrived). A line's open
  figure is owed minus every share's open part (`purchase_reads.owed_on_line`), so a share filled
  from the list waits for nothing. `purchase_places` adds `written_off` (by the write-off).
  The order's calls, Parts first, commit on the session handed in: `order_for_purposes`,
  `mark_arrived`, `take_back_arrival` (a whole arrival; partial with the tickets that move pieces
  on), `change_expected_date` — each under `locks.lock_purposes`, replaying its idempotency key,
  answering `Superseded` to a sequence not above the last; reads `shares_of`, `purchase_places`.
  Facts: `parts.purchase_share.arrived|arrival_taken_back|expected_date_changed|taken_from_list` (Aftersales),
  `parts.goods.received|receipt_taken_back|written_off|assigned_to_order` (Finance, ADR-277; document number = the purchase
  order's until goods receipts are numbered with deliveries, KAN-967); a share's facts carry its
  rising `shareVersion`, and decimals leave at their stored scale. A purpose names one car (409
  `parts_purchase_purpose_car_changed`); its plate (check 222) is plan step 8, unstamped until then.
  A contact merge moves purchase orders too (`supplier_references.REPOINTED`, held by a test).
- **The tallies run against Nexotec here:** `tests/parts/tally/purchases.py` (actions through
  `parts.public`, reader `NexotecPurchases` over `purchase_places`), the money tally in
  `tests/parts/tally/money.py` — pieces with no price counted as such, compared to the Rappen.
- **Each call commits or rolls back on the session handed in, replays included; most refusals leave
  the rollback to the caller** (the car refusal rolls back itself, in «Bestellt» and in `assign_to_purpose`) — the order's bridge (KAN-1006 PR-3, **not built**: nothing outside `app/parts` calls
  `order_for_purposes` yet) is to roll back on a refusal and hand Parts a session of its own (ADR-047).
