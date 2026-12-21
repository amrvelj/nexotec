---
paths:
  - "app/parts/models/stock.py"
  - "app/parts/services/stock.py"
  - "tests/parts/stock_support.py"
  - "tests/parts/test_kan965_*.py"
  - "alembic/versions/parts/99820a2ef694_*.py"
---
<!-- Maintainer note. KAN-965 PR-1 (2026-12-13): ADR-363 under ADR-260 (6), ADR-274 (1)–(3),
ADR-276. The slice page's section 3.4 is binding. Last verified against main@e3ef324 (2026-12-21). -->

# The shelf (stock row and journal)

- **One writer:** `services/stock.py`. Nothing else writes `parts_stock` or `parts_stock_movement`.
  A change locks with `lock_stock`: the articles' rows `FOR KEY SHARE` (sorted by id) first, then
  the stock rows `FOR UPDATE` sorted by (article, location); a first touch inserts `ON CONFLICT DO
  NOTHING`, then locks — before purchase lines and shares (`locks.py`). Only a stock article kept
  at that location has a row. Quantities at most 3 decimals, prices 4 (asserted).
- **The row is the journal's running total** (on hand, exact value, average, last sequence); the
  nightly reconciliation reports a row that disagrees. The journal is append-only at the database.
- **Arithmetic (ADR-363):** the average rounds half-up at ten decimals at a blend and nowhere else;
  values are exact at thirteen; work in `localcontext(_EXACT)` — every Decimal operator, a unary
  minus too, rounds to 28 digits otherwise. A booking leaves at the average; a receipt onto a level at
  or below zero sets the average to its price; below zero it also writes a «value difference» of
  level × (new − old average; never set = 0), naming its cause. Taking a booking back waits for
  Anto's ruling on its value below zero (KAN-965), then PR-4. Only a Stock purchase order's line
  is received (ruling 75). The sub-Rappen residue of rounding stays in the
  value. A booking from a shelf nothing came onto with a value costs 0, `cost_missing` (section
  3.3). A movement's value is the shelf's change: the money tally counts a difference negated.
- **Owed before PR-2 lets a stock row exist outside tests:** an article merge moves stock (ruling
  205, `article_merge.py`); «not kept here any more» is refused while there is stock (decision
  204, `articles.py`). Then the dialogs, numbers, holds, switch and Finance facts (PR-2 to PR-6).
