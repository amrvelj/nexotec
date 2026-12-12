---
paths:
  - "app/sales/services/contract*.py"
  - "app/sales/api/contracts.py"
  - "app/sales/services/stock_item_purchase.py"
  - "app/sales/services/pipeline_link.py"
  - "tests/sales/test_sales_contract_*.py"
  - "tests/sales/test_kan928_contract_reopen.py"
  - "tests/sales/test_kan943_contract_*.py"
  - "tests/sales/test_sales_trade_in_lock.py"
---
<!-- Maintainer note. Split out of sales.md by KAN-1138 (2026-12-12) for the full-stack sales
scenario's byte budget; the text is sales.md's as it stood at main@cdcfcf4. ADR-050, ADR-052, ADR-065, ADR-083, ADR-347. -->

# Sales: contract rules

- **ADR-050 — `sales_contract` superseded the legacy `transaction` table**, dropped (KAN-555,
  ADR-117). A legacy contract stays `CONFIRMED`; `request_invoice` and `cancel_contract`
  refuse it (`legacy_sale`: the old system invoiced it), so its offer never frees
  (`test_sales_contract_legacy_refusal.py`).
- **A contract cancelled before signing reopens to pending** (Anto, KAN-928 option 1; ADR-347;
  `contract_reopen.py`): offer locked first; refused when signed, its offer cancelled or
  contracted again, its buyer do-not-contact or merged. Every `sales.contract.*` fact carries
  `reopenCount` (`contract_events.py`); the deal row's `contract_signed_at` disables it early.
- **Purchase gate at invoicing, not at confirmation** (ADR-052, K-12, FR-I-12): `request_invoice` refuses a
  car the replica shows as not bought. A contract may be confirmed — and the car reserved — first.
  Confirming a manual configuration makes a pipeline item, created reserved by Stock and released
  on `sales.contract.cancelled`; Sales records it on the contract from `inventory.stock_item.added`
  (`vehicle_source` stays `manual`) and makes no reservation call for it.
- A contract needs a vehicle and a price before confirmation and before its document
  (`services/contract_completeness.py`, one rule). **CHF 0.00 is a price**; only an empty one is
  `missing_price`.
- **A pending contract is editable, a confirmed one frozen** (ADR-083): its edits run the offer's
  own code (`PricedDeal`, `deal_editing` — the one vehicle-and-price edit), it holds the offer's
  pricing inputs and line items, and a non-pending one refuses every write. **Never give the
  contract a second copy of a pricing rule.**
- **Every offer and contract route that changes the row loads it `for_update`**, so the second
  of two saves is a stale-version 409 — If-Match alone would let an edit
  land after signing. A trade-in save is one transaction holding that lock to its commit
  (`test_sales_trade_in_lock.py`).
- **A failed confirmation compensates** (releases its reservation, reverts "used") under the
  contract's row lock on its own session, after ending its transactions; nothing once signed or
  without the row's lock (logged, left to the nightly run). Confirmation consumes the trade-in valuation first, then reserves the car
  (`valuation-trade-in.md`); an expired one refuses it, and a car that left stock cannot be signed
  again (`vehicle_left_stock`).
- An edit publishes no event — except a deal starting to hold a configuration id, which publishes
  `sales.{offer,contract}.configuration_attached` in its own transaction (`vehicle-configurator.md`).
- `TradeInRequest.contactId` is deprecated: ignored but for its 404 (Anto, KAN-562).
- **ADR-065** — a credit block stops contract confirmation, not the offer; an address-less
  contact is gated at confirmation (D-20). Do-not-contact refuses the offer, a contract straight
  from the contact, an attach and every confirmation; a merged contact every attach.

