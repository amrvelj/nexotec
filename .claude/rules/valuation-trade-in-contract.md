---
paths:
  - "app/sales/services/contract.py"
  - "app/sales/services/contract_compensation.py"
  - "app/sales/services/valuation_carry.py"
  - "app/valuation/services/contract_carry.py"
  - "app/valuation/public.py"
  - "tests/valuation/test_valuation_contract_carry.py"
  - "tests/sales/test_sales_contract_*.py"
  - "tests/cross_context/test_kan928_*.py"
  - "tests/valuation/test_kan928_*.py"
---
<!-- Maintainer note. ADR-047, ADR-066, ADR-131. Split out of valuation-trade-in.md by KAN-1138
(2026-12-12) for the full-stack sales scenario's byte budget; the text is that file's as it stood
at main@a97db16, the one pointer to the moved rules updated. -->

# A trade-in valuation at the contract

- **A contract consumes its trade-in valuation at confirmation**: `confirm_contract` calls
  `valuation.public.consume_valuation_for_contract` on its own session (ADR-047) **before**
  reserving the car, so a refusal never leaves a reservation to undo. **One valuation may back
  several contracts** (Anto) — the same VIN may be in pipeline twice, never twice in stock. Past
  `valid_until` it refuses the confirmation (`trade_in_valuation_expired`); a draft does not. If
  the reservation or the contract's commit fails, `revert_valuation_use` undoes "used" only when
  that confirmation set it and no other signed contract carries it; each compensation runs even if
  the other fails, and neither once signed or without the contract row's lock (`sales-contracts.md`). **Cancelling a signed contract leaves it used**
  (ADR-066). **Only a signed deal uses a valuation.**
- **Valuation answers from its own `valuation_contract_carry` rows, never by asking Sales**
  (ADR-131): Sales' calls write them (`sales/services/valuation_carry.py`) — pending before a
  contract starting to carry it commits, signed after signing, released after a pending cancel or a
  replacement; signed is final (ADR-066).
- **The signing hands the buyer over** (Anto, KAN-928): a signed contract's buyer becomes the contact of
  its trade-in valuation when it names none (`contract_carry.take_buyer_as_contact`, its own commit after the
  signed row, audited); one naming a contact keeps it (KAN-929 Q1). «Kontakt zuordnen» refuses a used one, or one an
  open contract carries (`open_contract_carries_it`).
