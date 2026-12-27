"""KAN-914 (D-A-49, ADR-NEW-914-b): the table `standard_text_delegation` is dropped.

Platform migration `e3a8c5d2f714`, run for real: at the heads the table is gone; the downgrade
recreates it in the shape the chain had built — columns, keys, indexes and the CHECK with its six
categories, compared with a database the chain built from empty up to the revision before — and
empty. What was granted stays readable in the audit log.
"""

import os

import pytest
from sqlalchemy import create_engine, text

from tests.migration_support import migrated_copy, run_alembic, scratch_database

pytestmark = pytest.mark.skipif(not os.environ.get("DMS_TEST_DATABASE_URL"), reason="Postgres-only (ADR-011)")

_BEFORE = "4c7d91e0b6a2"
_TABLE = "standard_text_delegation"


def _exists(url: str) -> bool:
    engine = create_engine(url)
    try:
        with engine.connect() as conn:
            return conn.scalar(text("SELECT to_regclass(:name) IS NOT NULL"), {"name": _TABLE})
    finally:
        engine.dispose()


def _shape(url: str) -> dict[str, list]:
    engine = create_engine(url)
    try:
        with engine.connect() as conn:
            return {
                "columns": conn.execute(
                    text(
                        "SELECT column_name, data_type, character_maximum_length, is_nullable, column_default"
                        " FROM information_schema.columns WHERE table_name = :t ORDER BY ordinal_position"
                    ),
                    {"t": _TABLE},
                ).all(),
                "constraints": conn.execute(
                    text(
                        "SELECT conname, pg_get_constraintdef(oid) FROM pg_constraint"
                        " WHERE conrelid = to_regclass(:t) ORDER BY conname"
                    ),
                    {"t": _TABLE},
                ).all(),
                "indexes": conn.execute(
                    text("SELECT indexname, indexdef FROM pg_indexes WHERE tablename = :t ORDER BY indexname"),
                    {"t": _TABLE},
                ).all(),
            }
    finally:
        engine.dispose()


def test_the_table_is_gone_and_the_downgrade_recreates_it_as_the_chain_built_it():
    with scratch_database() as original:
        run_alembic(original, "upgrade", _BEFORE).expect_ok()
        built = _shape(original)
    assert len(built["columns"]) == 7
    assert "whatsapp" in dict(built["constraints"])["ck_standard_text_delegation_category_enum"]

    with migrated_copy() as url:
        assert not _exists(url)
        run_alembic(url, "downgrade", _BEFORE).expect_ok()
        assert _shape(url) == built
        engine = create_engine(url)
        try:
            with engine.connect() as conn:
                assert conn.scalar(text(f"SELECT count(*) FROM {_TABLE}")) == 0
        finally:
            engine.dispose()
        run_alembic(url, "upgrade", "heads").expect_ok()
        assert not _exists(url)
