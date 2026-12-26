---
paths:
  - "app/**/models/**"
  - "app/core/*_model.py"
  - "app/core/enum_type.py"
  - "app/core/text_collation.py"
  - "alembic/env.py"
  - "alembic/versions/**/*index*.py"
  - "alembic/versions/**/*unique*.py"
  - "alembic/versions/**/*collat*.py"
  - "tests/test_migration_lock_spans_autocommit_blocks.py"
  - "tests/test_migrated_enum_checks.py"
  - "tests/test_migrated_schema_matches_models.py"
  - "tests/schema_diff_support.py"
  - "tests/core/test_stored_enum.py"
  - "tests/architecture/test_enum_columns_use_stored_enum.py"
  - "tests/architecture/test_text_sort_indexes_use_the_collation.py"
  - "scripts/check_concurrent_alembic_upgrade.py"
---
<!-- Maintainer note. ADR-134, ADR-190. Split out of migrations.md (which loads beside this file) by KAN-1601:
what only an index, an enum column or the upgrade's lock needs. Last verified against main@29d1b5e (2026-12-25). -->

# Migrations: locks, indexes and enum columns

- **Concurrent upgrades are serialised for the whole run** (ADR-134): `alembic/env.py` takes a
  session-level advisory lock, polled with `pg_try_advisory_lock`, held until the run ends — never
  wait for it in SQL (a waiting statement's snapshot deadlocks a `CREATE INDEX CONCURRENTLY`). An
  index on a large or hot table is built or dropped `CONCURRENTLY` inside
  `op.get_context().autocommit_block()`, in a migration of its own: what precedes the block has
  committed, so a failure leaves an `INVALID` index — begin with `DROP INDEX CONCURRENTLY IF
  EXISTS` so a rerun repairs it, and declare the index on the model. Everything else is one
  transaction per upgrade (`tests/test_migration_lock_spans_autocommit_blocks.py`).
- **Enum columns are `StoredEnum`** (`app/core/enum_type.py`; an architecture test), holding the
  member's **`.value`** only; raw SQL compares the value (`status = 'pending'`). Each carries
  `ck_{table}_{column}_enum`. Autogenerate renders it in a new table but does not compare CHECKs:
  a migration adding an enum column to an existing table, or a member, writes the constraint by
  hand with `enum_check_name`/`enum_check_condition`'s exact name and wording
  (`tests/test_migrated_enum_checks.py`).
- **An index behind a word sort** is over `text_sort_index_key` (`app/core/text_collation.py`, KAN-740,
  ADR-190): `alembic/env.py`'s `include_object` keeps it out of autogenerate and `alembic check`, so
  its migration is hand-written and it is compared by `pg_get_indexdef`
  (`schema_diff_support.py`, run by `test_migrated_schema_matches_models.py`).
