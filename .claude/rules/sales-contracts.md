---
paths:
  - "app/sales/services/contract*.py"
  - "app/sales/services/invoice_handover.py"
  - "app/sales/services/stock_item_purchase.py"
  - "app/sales/services/document.py"
  - "app/sales/services/priced_deal.py"
  - "app/sales/services/deal_projection.py"
  - "app/sales/services/pipeline_link.py"
  - "app/sales/models/contract*.py"
  - "app/sales/models/deal.py"
  - "app/sales/schemas/deal.py"
  - "app/sales/models/stock_item_purchase.py"
  - "app/sales/services/keeper_label.py"
  - "app/sales/schemas/contract*.py"
  - "app/sales/api/contract*.py"
  - "app/sales/consumers.py"
  - "tests/sales/test_sales_contract*.py"
  - "tests/sales/test_sales_invoice*.py"
  - "tests/sales/test_sales_confirm_compensation_race.py"
  - "tests/sales/test_sales_lifecycle_reservation.py"
  - "tests/sales/test_sales_manual_configuration_link.py"
  - "tests/sales/test_sales_seller_only_write.py"
  - "tests/sales/test_kan928_deal_*.py"
  - "tests/sales/test_sales_idempotency.py"
  - "tests/sales/test_sales_trade_in_valuation_use.py"
  - "tests/architecture/test_adr_047_no_shared_transaction.py"
  - "alembic/versions/sales/*contract*.py"
  - "alembic/versions/sales/*stock_item_purchase*.py"
  - "tests/sales/test_sales_offer_contract_api.py"
  - "tests/sales/test_kan928_contract_*.py"
  - "tests/sales/test_kan555_*.py"
  - "tests/sales/test_kan943_contract_*.py"
  - "tests/sales/test_kan955_*.py"
  - "tests/sales/test_kan1176_*.py"
  - "tests/sales/test_kan1375_contract_*.py"
  - "tests/sales/test_kan1376_*.py"
  - "tests/sales/test_kan1378_*.py"
  - "tests/sales/test_kan1563_*.py"
  - "app/finance/**"
---
<!-- Maintainer note. PRD-Sales v2; ADR-046, ADR-050, ADR-052, ADR-347, ADR-361. Split out of sales.md by
KAN-1138 (2026-12-15) for the full-stack sales scenario's budget: the rules only contract code (and Finance,
which invoices contracts) needs. What binds offer code too (one live contract per offer, row locks, the
pending/frozen contract, do-not-contact) stays in sales.md, which loads beside this file for every app/sales path. Last verified against main@e3ef324 (2026-12-21). -->

# Sales: the contract's lifecycle

## Events and the purchase replica
- **ADR-046 — two contract events:** `sales.contract.confirmed` at signature (it carries the pricing
  snapshot) and `sales.contract.invoice_requested` at hand-off — never one name for both. **Once per
  contract** (Anto, KAN-539): `invoice_requested_at` is stamped in the outbox row's transaction, with who asked
  (`invoice_requested_by` and its name as it stood, never refreshed — ADR-386; reconciled; KAN-1176), and
  a second request is refused before any write — contracts requested before the stamp existed too.
- **ADR-052 — `is_invoiceable` is Stock's fact.** Sales keeps a replica **per stock item**
  (`sales_stock_item_purchase`, from `inventory.stock_item.purchased`) and never queries Stock on
  the invoicing path; `SalesContract.is_invoiceable` is **derived on read**.
  `inventory.stock_item.storno` deletes the replica row (locked first) unless Stock holds the car as
  bought again — re-read through `inventory.public.is_stock_item_purchased`, since delivery is
  unordered; only that consumer reads asynchronously, `request_invoice` reads the replica alone for its gate
  (ADR-052 addendum); the margin it fixes reads Stock (`sales-pricing.md`).
- **ADR-050 — `sales_contract` superseded the legacy `transaction` table**, dropped (KAN-555,
  ADR-117). A legacy contract stays `CONFIRMED`; `request_invoice` and `cancel_contract`
  refuse it (`legacy_sale`: the old system invoiced it), so its offer never frees
  (`test_sales_contract_legacy_refusal.py`).

## Creating, signing and reopening
- **A contract starts from exactly one of an offer, a contact or a stock car**.
  From a car it is a pending contract with that car (Path A, in the creating transaction); its
  buyer is picked as an offer's is (`sales.md`).
- **No contract is signed without a buyer** (`missing_contact`, before the vehicle and price
  gates). A pending contract priced without inputs takes a PATCH carrying `contactId` alone,
  `ownerUserId` alone or the legal-text picks alone (KAN-1329), price untouched, and can still be confirmed or cancelled; any other field is
  `contract_priced_without_inputs`.
- **A contract cancelled before signing reopens to pending** (Anto, KAN-928 option 1; ADR-347;
  `contract_reopen.py`): offer locked first; refused when signed, its offer cancelled or
  contracted again, its buyer do-not-contact or merged. Every `sales.contract.*` fact carries
  `reopenCount` (`contract_events.py`); the deal row's `contract_signed_at` disables it early.
- **What is agreed after signing** lives in rows beside the contract with their own version and `If-Match`
  (ADR-408 (1); the handover appointment `sales_contract_handover`, KAN-1375, ADR-414; a deposit, the registration): they never move the contract's version.
- **Signing is today** (KAN-1563, Anto, A): `signed_at` is the server's stamp, no field sets it. The
  confirm body's optional `deliveryDate` fills the handover row in the signing's own transaction
  (`contract_handover.write_handover`); the Kaufvertrag prints that day and a blank «Ort, Datum» line
  above each signature.
- **The agreed deposit** (KAN-1376, H-1, H-1b; `contract_deposit.py` holds its rules): `deposit_amount` (free, above
  zero, at most `payable`) and `deposit_due_date`, edited while pending and frozen, in the version row
  and in the confirmed event. **The limit is judged where `payable` is written**, so a price, trade-in, line or
  car cannot leave a deposit above it, and again at confirmation with the due day. After signing each
  amount is an append-only `sales_contract_deposit_agreement` row (`PUT …/handover/deposit`, the
  handover's `If-Match`), never below the signed one. The amount is a private figure; no money, tick or
  event is recorded and nothing waits for it (ADR-408 (3)). It is not the leasing down payment.
- **The registration** («Einlösung», KAN-1378, H-6, H-7, H-10; `contract_registration.py` holds its list):
  `sales_contract_registration` (who registers, «Halter, falls abweichend», the remark) and one
  `sales_contract_registration_point` row per saved point, on a signed contract, each under its own `If-Match`;
  a missing row is an open point. The list is fixed: MFK once added by hand (the term «ab MFK» is HO-03),
  Code 178 on leasing only. A change of who registers hides points, never deletes them; no point is saved
  before the car has its vehicle record. An open point holds nothing (H-9): it is the deal row's
  `papers_open`. The keeper's name follows its contact after signing too (`keeper_label.py`); merged with the
  buyer, he is no longer named (`contact_merge.py`): empty means the buyer.
- **The plate the car leaves with** (KAN-523; KAN-1379, H-8, FR-S-16; `contract_plate.py`) has one editor, the point
  «Kontrollschilder»; `request_invoice` types it only where the list has none (409 `invoice_plate_already_set`). The car
  carries it from «eingelöst am», else from the invoice request, never from the delivery date. Whatever changes that ends in
  `state_plate`: it asks the group's register (`vehicle.public.check_plate_handover`, its own session; another car is named
  until the user confirms the move) and publishes `sales.contract.plate_recorded`, whole and numbered, with what it
  replaces. Reconciliation reports one Vehicle has not taken in a day. No log row holds a plate, only that one was set or changed.
- A contract needs a vehicle and a price before confirmation and before its document
  (`services/contract_completeness.py`, one rule). **CHF 0.00 is a price**; only an empty one is
  `missing_price`.
- **Creating a contract writes its document** (Anto, KAN-955; `contract_document.py`), in the creating transaction,
  once it has a buyer, a car and an entered price. **The signed contract's document says what was signed**: a
  new version is written at signing, when what is printed has changed (KAN-955), in the signing's transaction,
  before its version row. Compared is the whole print with the newest document, dated as that one: its content
  (the confirm body's delivery day, the buyer's address and the legal texts included), language and letterhead
  location. The version row freezes the legal texts of that paper and the buyer's address on it (`buyer_address`,
  KAN-1623): a signed contract prints that address from then on, one signed before it the current one. After signing
  none is written by itself.
  A standard text nobody can fill (422) or a legal text the Betrieb lacks (409 `contract_text_missing`) leaves the
  new contract without one and refuses the signing before anything is reserved.
- **What signing puts into stock names brand and model** (Anto, KAN-955): the ordered car and a configured trade-in,
  by their configurations as they stand (422 `configuration_needs_brand_and_model`, `trade_in_needs_brand_and_model`).
  It renames nothing: the contract keeps its names; Stock takes the configuration's (`inventory.md`).

## Confirmation and invoicing
- **Purchase gate at invoicing, not at confirmation** (ADR-052, K-12, FR-I-12): `request_invoice` refuses a
  car the replica shows as not bought. A contract may be made and confirmed — and the car reserved — first.
- **A contract holds its stock car from its creation on** (Anto, 24.12.2026; ADR-420, KAN-1588; `contract_reservation.py`):
  creation, a pending contract's change of car and «Wieder öffnen» reserve it last, on a session of its own, before Sales
  commits; a car another contract holds is Stock's 409 `vehicle_reserved` and nothing is written. The confirmation asks again (idempotent).
  `release_unless_named` alone gives a car back (another car, cancelled, a failed commit): under the contract's row lock, never
  while the contract as committed names it; it logs and never raises, Stock's sweep does the rest. `scripts/backfill_pending_contract_reservations.py`
  asks for the contracts from before. The change publishes `sales.contract.vehicle_changed`.
  Confirming a manual configuration makes a pipeline item, created reserved by Stock and released
  on `sales.contract.cancelled`; Sales records it on the contract from `inventory.stock_item.added`
  (`vehicle_source` stays `manual`) and makes no reservation call for it.
- **«Eintausch ist da»** (KAN-1566, FR-S-33): `services/trade_in_arrival.py` alone writes the contract's four
  `trade_in_received_*` fields: a seller's click on a confirmed contract (only that note can be taken back),
  `request_invoice` at the latest (refusing nothing), later the handover record. Its facts
  `sales.contract.trade_in_received` (day, source, car, contact, responsible seller's id) and `…_taken_back` carry no name, no amount.
- **A failed confirmation compensates** (reverts "used"; the car stays the pending contract's, KAN-1588) under the
  contract's row lock on its own session, after ending its transactions; nothing once signed or
  without the row's lock (logged, left to the nightly run). Confirmation consumes the trade-in valuation first, then reserves the car
  (`valuation-trade-in-contract.md`); an expired one refuses it, and a car that left stock cannot be signed
  again (`vehicle_left_stock`), nor one deleted from it (`vehicle_removed_from_stock`, refused before either; KAN-926).
