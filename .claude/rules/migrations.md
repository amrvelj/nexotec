---
paths:
  - "alembic/**"
  - "alembic.ini"
  - "app/**/models/**"
  - "app/core/*_model.py"
  - "app/model_registry.py"
  - "app/core/enum_type.py"
  - "app/core/text_collation.py"
  - "app/db.py"
  - "tests/**/test_migrated_*.py"
  - "tests/test_migration_*.py"
  - "tests/architecture/test_migration_seed_sources_are_frozen.py"
  - "tests/architecture/test_model_registry_imports_every_model.py"
  - "tests/architecture/test_enum_columns_use_stored_enum.py"
  - "scripts/check_concurrent_alembic_upgrade.py"
---
<!-- Maintainer note. ADR-015 (PR-3 chains), ADR-011, ADR-021, ADR-088, ADR-133, ADR-134, rule 2. KAN-615
(2026-11-13) cut it to the invariants; data-migration scripts are migrations-scripts.md. Last verified against main@e3ef324 (2026-12-21). -->

# Schema and migrations

- **`alembic upgrade heads` — plural.** One chain per context under `alembic/versions/<context>/` (contact's:
  `customer/`),
  each rooted in a labelled branch root off the frozen shared trunk (`b36486886126`; the trunk's
  revisions never move) (ADR-015). Tables of `app/core/*_model.py` go in the `core` chain. A new
  migration descends from its own context's branch — `alembic revision -m "…" --head
  customer@head` (`--autogenerate` when models changed) — and never writes another context's
  tables. The one read: a backfill of a new three-column label may read the owner's table once, with
  `depends_on` naming the revision that made the column, skipped offline (ADR-390; sales `a4c9e2d7f1b3`,
  customer `d4a1f6c8e3b7`, integration `ab2382228f1e`). One exception, once: worktime's `d4a6190be27c`
  copies the working hours out of planning's tables, a fact's move to its new owner (ADR-522 (3)); a further move is
  an ADR. A `depends_on` never names another chain's head, which `alembic_version` would then not hold (worktime's
  empty `a93c1f6e52d8`). A stub context's first migration needs a new labelled branch root and its folder in
  `alembic.ini`'s `version_locations`.
- **Two heads in one chain:** on a branch, re-parent the branch's own revision onto the other one;
  once both are on `main` (a deploy may hold both), join them with an empty in-chain merge revision
  — never re-parent a revision already on `main` (KAN-974). A merge across two contexts is never
  right: `tests/test_alembic_chain.py` fails on a head carrying two branch labels.
- **A migration is part of the plan** shown before building. **Migrations already on `main` are
  immutable** (a hook blocks every way of changing one): fix a bad one with a corrective migration.
- **An index, an enum column or a lock** (`CONCURRENTLY`, the advisory lock, `StoredEnum`, a word sort): read
  `migrations-models.md` first. **Rows a migration inserts are literals** (ADR-133): `migrations-seeds.md`.
- **No cross-context foreign keys** (rule 2): another context's id is the three-column pattern
  (GUID + owner comment, label, `labelRefreshedAt`), never a `ForeignKey`.
- **A new model module is imported in `app/model_registry.py`** — autogenerate, the test schema and
  every script see only what it registers (`test_model_registry_imports_every_model.py`).
- **A newly required column or request field is a breaking contract change**: an explicit decision
  up front (the D-03/D-04 precedent), never a side effect of a fix.
- **A data step is guarded for offline mode:** under `--sql` every `execute` on `op.get_bind()`
  returns `None`, so a migration reading rows checks `context.is_offline_mode()` first and emits a
  comment instead (`op.execute("-- <step> skipped: it reads rows and needs a live database")`);
  DDL renders as usual. Older data migrations break an offline render across them (README,
  "Database migrations").
- **The migrated schema is the models' schema, exactly** (no allowlist):
  `tests/test_migrated_schema_matches_models.py` fails on anything `alembic check` reports, on an
  index whose stored definition differs (a partial index's `WHERE` included), and on an index or
  constraint only one side has by name. Declare every index and constraint on the model with the
  migration's exact name and shape; a missing column comment is fixed by a comment-only migration
  in that context's chain.
- Migration tests: `tests/migration_support.py` (`tests-harness.md`).
- `scripts/dev/check` mirrors CI's two migration runs when migrations, models or what a migration
  run loads change (empty → seed → downgrade to CI's target → upgrade → two concurrent upgrades;
  main's heads → seed → upgrade → verify): a `downgrade()` is exercised, so it must work.
