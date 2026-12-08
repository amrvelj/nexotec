---
paths:
  - "app/aftersales/services/departure.py"
  - "app/aftersales/services/stays.py"
  - "app/aftersales/models/service_stay.py"
  - "tests/aftersales/test_kan817_departure.py"
  - "tests/aftersales/test_slice1_acceptance_checks.py"
  - "tests/architecture/test_one_departure_writer.py"
  - "frontend/apps/dms/src/modules/aftersales/components/order-detail/HandoverDialog*"
  - "frontend/apps/dms/src/modules/aftersales/components/order-detail/CarLeavesDialog*"
---
<!-- Maintainer note. KAN-817 (AS1-14); section 3.4, D12 and checks 38-42 of «Build slice 1 - the order backbone»
https://app.notion.com/p/4223e79334dd81d8b83bc1fbf4376c74 (version 0.6); ADR-213 (Decision C), decisions 77, 318, ruling 63.
Last verified against main@ddd3bda (2026-12-07). -->

# Aftersales: the car leaves

- **The car leaves (KAN-817, ADR-247; table 3.4, D12; `services/departure.py`).** `_gate` (orders, time; later «nicht verkehrssicher»)
  then `_depart`, the one writer of a stay's end (`test_one_departure_writer.py`). `POST …/handover`: every live order of the
  stay ready for billing (409 `service_stay_order_not_ready_for_billing`, check 39), one step for all (check 40); taker
  contact («Auftraggeber») · driver · other by name, never a company (422 `service_stay_taker_is_company`); key ticked; mileage (lower kept,
  flagged); a Kreditsperre needs the payment recorded (KAN-1005, ruling 210, check 52; it replaced the tick `paymentReceived`): `payment` `{amount, method}` (cash · card · twint · transfer; 409 `service_stay_payment_not_recorded`, without a Kreditsperre 422 `…_not_asked`; at least the total of the orders that leave, Anto D2 = A, else 409 `…_below_total` with `amount`, `total`, `missing`; at the handover only — a correction records what was really received), kept as `service_stay_payment` with who took it (the desk's user, name frozen) and when — append-only, the database refuses UPDATE/DELETE (ADR-276). A wrong entry: `POST …/handover-payments/{id}/corrections` (`{amount, method, reason}`, the order's If-Match, every held order's history `service_stay_payment_corrected`), a new entry naming the one it corrects, each entry corrected once (409 `…_already_corrected`). A tick from before reads `paymentAmountUnknown` («als Häkchen erfasst, Betrag nicht bekannt»); no backfill, no receipt. `POST …/cancelled-departure` («Fahrzeug geht: festhalten»):
  a cancelled order, no live order on the stay (409 `service_stay_held_by_other_order`), name and time ≥ arrival, ≤ now
  (check 41). The record is stored as shown (`departure_record`); `aftersales.service_stay.departed` carries the mileage to
  `vehicle`. `taken_by_contact_id` follows a contact merge (`order_references.py`) and is reconciled; its name stays as
  shown. D1's `carStillHere` marks a cancelled order whose car is here. The checks of section 7 (1–49, and of 50–54 those built so far: 50, 51 and 52 by KAN-1005, 53 by KAN-964) and their tests: `test_slice1_acceptance_checks.py`.
