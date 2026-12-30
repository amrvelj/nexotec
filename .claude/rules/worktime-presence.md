---
paths:
  - "app/worktime/models/presence.py"
  - "app/worktime/services/clock.py"
  - "app/worktime/services/intervals.py"
  - "app/worktime/services/stamps.py"
  - "app/worktime/reconciliation.py"
  - "alembic/versions/worktime/*presence*"
  - "tests/worktime/test_kan1876*"
---
<!-- Maintainer note. «PRD - Time & Absence» https://app.notion.com/p/4443e79334dd81d683e3e6a8597104c2 (binding),
ADR-522. Written by KAN-1876 (2026-12-30); loads beside worktime.md. -->

# Presences — «Kommen» and «Gehen»

- **`worktime_presence` is one row from «Kommen» to «Gehen»**, on the person (`worktime_person`), of the local day it
  started on, whatever hour it ends. At most one is open per person and day, by a partial unique index. Two Betriebe of
  one user know nothing of each other's.
- **«Gehen fehlt» is no state:** it is an open presence of an earlier day. Nothing runs at midnight, and no tap ends it;
  its end is asked for.
- **Every write of a person's time holds `locks.lock_person` first** and reads the clock after it (`clock.now`, the one
  clock, which tests set). A second tap finds what the first wrote and writes nothing. No version of the person moves.
- **Whole minutes, cut and never rounded**, both ends alike; the exact instants stay in `…_recorded_at`. Durations are
  between instants (`intervals.py`), never wall-clock times.
- **Stamping is refused only to somebody without a pattern in force that says `stamps`**; no hour, day off, holiday or absence
  refuses it. An open presence can always be ended.
- **Append-only in the database:** a presence is never removed and only its times move; its person, day and first origin
  stay. Every time entered by hand, a missing end completed among them, writes a `worktime_presence_correction` with old
  and new times in the same transaction: the night reports times that neither a stamp nor a correction accounts for.
- **A stamp writes no audit row** (the presence is the record, as with the order's clock). **No location of the phone** is taken or kept,
  and `source` is what the client says: shown, deciding nothing.
