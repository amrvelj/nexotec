---
paths:
  - "tests/conftest.py"
  - "tests/*_support.py"
  - "tests/demo_models.py"
  - "tests/postgres_only.py"
  - "tests/checkout_guard.py"
  - "tests/test_postgres_test_isolation.py"
  - "tests/test_demo_models_off_production_base.py"
  - "tests/**/test_*migrat*.py"
  - "tests/test_client_fixture_releases_its_engine.py"
---
<!-- Maintainer note. ADR-011, ADR-130 (per-worker databases), ADR-301. Moved out of tests.md by KAN-615
(2026-11-13). Last verified against main@e3ef324 (2026-12-21). -->

# The Postgres test harness

- **The schema is built once per session** (`tests/conftest.py`), not per test. Every test starts
  with every table empty (`TRUNCATE`) and without planner statistics, except what two autouse
  fixtures seed: the `country` reference list (`_seed_country_reference_list`) and the
  notification catalogue, `notification_event` (`_seed_notification_catalogue`, KAN-216). Any DDL a test runs
  (an event trigger counts it), or an `ANALYZE`/`VACUUM` of a test table, has the schema rebuilt
  before the next test.
- A session from the `engine` fixture left open in a transaction holding a lock on a test table
  fails that test at its teardown and is terminated so the run goes on; a connection opened any
  other way is not ended and can block the next test until `lock timeout`. The test role must be
  a superuser, as CI, docker compose and `scripts/dev/cloud-postgres` make it.
  `tests/test_postgres_test_isolation.py` pins the reset, the rebuild and the session check.
- `Base.metadata` holds production tables only: test-only models sit on `DemoBase`; conftest
  builds and resets both (`TEST_METADATA`; `tests/test_demo_models_off_production_base.py`).
- **`pytest -n auto` gives every worker its own database** (`<name>_gw0`, `_gw1` …): conftest
  creates it (dropping first one a killed run left behind, KAN-773), builds the schema as for the single one and drops it at the end (ADR-130).
- **A run refuses another checkout** (KAN-783, `tests/checkout_guard.py`): `pytest_configure` exits
  (code 4) when `sys.prefix` is another checkout's `.venv`, or `DMS_TEST_DATABASE_URL` names another
  checkout's `dms_test_<slug>` — only the own name, its `_gw<n>` and the suite's listed scratch suffixes pass (KAN-802,
  `_DERIVED`; a new derived name is added there), and git failing to say worktree-or-not refuses; names outside that
  scheme (CI's) are not judged.
- **A migration test takes its database from `tests/migration_support.py`** (KAN-1017, ADR-301): `migrated_copy()`
  is a copy of a per-worker template migrated once to `heads`, and `run_alembic` runs Alembic in-process; only a
  test of the command line itself (two concurrent upgraders, `--sql`, the lock across an autocommit block) keeps
  a subprocess.
- **A test that runs DDL or an `ANALYZE` runs on a copy, not the shared schema** (KAN-1122): a module overrides
  `engine` with `migration_support.migrated_test_engine()` (a copy with emptied tables), or with `engine_for()` so only
  the tests asking for a `migrated_database` fixture move; a session left in a transaction there fails the test too. A copy
  is built by the migrations: no `DemoBase` table, autovacuum on, and a table the migrations seeded may keep
  the template's planner statistics — a plan test runs its own `ANALYZE` there.
- **A test's engine is released at teardown** (KAN-1140): the `client` fixture (`client_on`) overrides
  `get_db`/`get_session_factory` with two module-level functions, never closures made per test (FastAPI caches
  dependency callables); `release_engine` (the `engine` fixture's teardown) empties the ORM's per-dialect flush
  caches (`tests/test_client_fixture_releases_its_engine.py`).
