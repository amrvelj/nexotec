---
paths:
  - "app/sales/reconciliation.py"
  - "app/valuation/reconciliation.py"
  - "app/inventory/reconciliation.py"
  - "tests/cross_context/test_trade_in_valuation_reconciliation.py"
  - "scripts/backfill_valuation_contact_from_signed_contract.py"
---
<!-- Maintainer note. Rule 10; ADR-066, ADR-074, ADR-107; KAN-928. Split out of valuation-trade-in.md by KAN-1044
(drift audit 2026-12-07) for the full-stack sales scenario's byte budget. Last verified against main@e3ef324 (2026-12-21). -->

# Trade-in reconciliation

- **Nightly reconciliation reports, never repairs:** a stamp over an hour old that no signed
  contract of its dealership carries; a signed contract's unstamped trade-in valuation
  (`sales-reconciliation.md`); a `valuation_ref` naming no valuation or differing from its
  `final_offer`; a `vehicle_vin` differing from its vehicle's VIN; carry rows disagreeing with Sales; a valuation
  naming no contact behind a signed carry row over an hour old (the buyer hand-over failed;
  `scripts/backfill_valuation_contact_from_signed_contract.py` repairs it). The stamp and the hand-over these
  checks watch: `valuation-trade-in-contract.md`; the carry rows: `valuation-trade-in.md`.
