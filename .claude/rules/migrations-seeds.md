---
paths:
  - "app/platform/reference_data_seed/**"
  - "app/platform/services/standard_text_seed.py"
  - "app/platform/identity/services/notification_catalogue.py"
  - "alembic/versions/platform/**"
  - "alembic/versions/**/*seed*.py"
  - "tests/architecture/test_migration_seed_sources_are_frozen.py"
  - "tests/platform/test_migrated_notification_catalogue.py"
---
<!-- Maintainer note. ADR-133. Split out of migrations.md (which loads beside this file for a migration) by
KAN-1601. Last verified against main@29d1b5e (2026-12-25). -->

# Migrations: the rows a migration inserts

- **A migration's seed rows are literals in the migration** (ADR-133), never read from an
  application module that keeps moving; keep an equality test between them and the application's
  declaration (`tests/platform/test_migrated_notification_catalogue.py` is the pattern). Four shipped platform
  migrations import their rows; their sources are frozen by digest
  (`tests/architecture/test_migration_seed_sources_are_frozen.py`, which also refuses a migration
  importing a bounded context). A change to a frozen source is a new data migration with its own
  name; never update a digest.
