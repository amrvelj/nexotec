---
paths:
  - "scripts/seed_staging_demo.py"
  - "tests/test_seed_staging_demo.py"
  - "scripts/seed_test_betrieb*.py"
  - "tests/test_seed_test_betrieb*.py"
  - "scripts/retire_staging_shared_demo_user.py"
  - "scripts/staging_start.py"
  - "tests/test_kan1119_staging_start.py"
  - "app/platform/organisation/services/marked_test_dealership.py"
  - "tests/architecture/test_test_dealership_marker_has_one_writer.py"
---
<!-- Maintainer note. ADR-113, ADR-310 (as amended), ADR-368; KAN-962, KAN-1119. Split out of platform-users.md by
KAN-1164/KAN-1275 (2026-12-21), its budget being full. Last verified against main@e3ef324 (2026-12-21). -->

# Staging's start-up scripts, its demo seed and the test Betrieb

- Two seeds activate a user on the row. One is `scripts/seed_staging_demo.py`'s local path, which activates its demo user on
  the row; its `create` audit rows are system writes (`actor_id=None` + `system_reason`, from
  `scripts/` only — `test_system_actor_only_from_scripts.py`). Any other environment but `staging`
  is refused. **The demo Betrieb has no shared login on staging** (ADR-113): the seed invites the first manager and keeps
  `mfa_enforced` on; README › Staging sign-in is the runbook.
- The other (ADR-310, KAN-962): `scripts/seed_test_betrieb.py` activates the three users of
  Claude Code's test Betrieb «Claude Testgarage AG» (its own group) on staging and locally, sets their
  passwords from `DMS_TEST_BETRIEB_*_PASSWORD` and keeps that Betrieb's `mfa_enforced` off; no one else.
  Found by UID, only if it created it; accepts the legal texts there (KAN-962 D4); enters two sample absences of technicians, dated from today, while the person has none (KAN-1873), and one yearly free day while the location has none (KAN-1882); marks it `is_test_dealership`, the mark's one writer
  (`test_test_dealership_marker_has_one_writer.py`); `organisation/services/marked_test_dealership.py` answers whether
  a Betrieb is the test one and trading.
- Staging's start command runs `alembic upgrade heads`, then `scripts/staging_start.py`, which runs the start-up
  scripts (`continue_contract_and_stock_number_ranges --commit`, `seed_staging_demo`, `retire_staging_shared_demo_user --commit`, `seed_test_betrieb`,
  `backfill_open_deal_margins --commit` (KAN-1327), `backfill_pending_contract_reservations --commit` (KAN-1588), `backfill_group_vehicle --commit` (KAN-1339), `check_stored_objects`) in one interpreter, each by its path as `__main__`; a failing one never stops the next or
  uvicorn (ADR-368, KAN-1119).
