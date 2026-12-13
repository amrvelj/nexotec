---
paths:
  - "app/parts/models/stock.py"
  - "app/parts/services/stock.py"
  - "tests/parts/stock_support.py"
  - "tests/parts/test_kan965_*.py"
  - "alembic/versions/parts/99820a2ef694_*.py"
---
<!-- Maintainer note. KAN-965 PR-1 (2026-12-13): ADR-363 under ADR-260 (6), ADR-274 (1)–(3),
ADR-276. The slice page's section 3.4 is binding. -->

# The shelf (stock row and journal)

- **One writer:** `services/stock.py`. Nothing else writes `parts_stock` or `parts_stock_movement`.
  A change locks its rows with `lock_stock` (row locks, sorted by (article, location); a first
  touch inserts `ON CONFLICT DO NOTHING`, then locks) — after articles' rows, before purchase
  lines and shares (`locks.py`). Only a stock article kept at that location has a row.
- **The row is the journal's running total** (on hand, exact value, average, last sequence); the
  nightly reconciliation reports a row that disagrees. The journal is append-only at the database.
- **Arithmetic (ADR-363):** the average rounds half-up at ten decimals at a blend and nowhere else;
  values are exact at thirteen; work in `localcontext(_EXACT)` — every Decimal operator, a unary
  minus too, rounds to 28 digits otherwise. A booking leaves at the average; a take-back returns at
  its booking's unit value, at most what is still out; an inflow onto a level at or below zero sets
  the average to its unit value; below zero it also writes a «value difference» of level × (new −
  old average), naming its cause. The sub-Rappen residue of rounding stays in the value.
- **Open until PR-4:** a booking before anything came in with a value refuses (`NoAverageYet`):
  Anto rules what it costs. The goods receipt dialog, correction, numbers, holds, module switch and
  Finance facts come with KAN-965 PR-2 to PR-6, each adding its kinds and columns.
