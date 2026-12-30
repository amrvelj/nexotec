"""ADR-276 (KAN-1005): what nobody may change is refused by the database.

`app.core.append_only` writes the trigger; a model declares it with `refuse_changes_on` (so the
test schema's `create_all` has it) and the owning migration installs it with `refuse_changes`.
Proved here with raw SQL: on every declared table, in the test schema and in a database
migrated to the heads; and the helper's two shapes — nothing changes, or only named columns.
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import create_engine, text

from app.core.append_only import REFUSING_TABLES, allow_changes_sql, refuse_changes_sql
from tests.append_only_support import assert_delete_refused, assert_update_refused, has_refusal_trigger
from tests.migration_support import migrated_copy, scratch_database
from tests.postgres_only import POSTGRES_SQL


def test_the_statements_name_the_table_and_refuse_both_operations():
    function, drop, create = refuse_changes_sql("probe_table")
    assert "CREATE OR REPLACE FUNCTION probe_table_refuse_change()" in function
    assert "TG_OP = 'DELETE'" in function and "ERRCODE = '23001'" in function
    assert drop == "DROP TRIGGER IF EXISTS trg_probe_table_refuse_change ON probe_table"
    assert create.startswith("CREATE TRIGGER trg_probe_table_refuse_change BEFORE UPDATE OR DELETE ON probe_table")
    assert allow_changes_sql("probe_table") == [
        "DROP TRIGGER IF EXISTS trg_probe_table_refuse_change ON probe_table",
        "DROP FUNCTION IF EXISTS probe_table_refuse_change()",
    ]


@pytest.mark.parametrize("name", ["Probe", "probe; DROP TABLE x", "probe-table", "", "a" * 41, "probe\n", " probe"])
def test_only_a_plain_identifier_is_written_into_ddl(name):
    with pytest.raises(ValueError):
        refuse_changes_sql(name)
    with pytest.raises(ValueError):
        refuse_changes_sql("probe", updatable_columns=[name])


def test_the_answer_and_its_lines_are_declared():
    """ADR-278 (7): the tables KAN-1005 owns. A later ticket adds its own (ADR-276 (2))."""

    assert {"service_order_job_answer", "service_order_job_answer_line"} <= set(REFUSING_TABLES)


@POSTGRES_SQL
def test_every_declared_table_carries_the_trigger_in_the_test_schema_and_the_migrated_one(engine):
    for table in REFUSING_TABLES:
        assert has_refusal_trigger(engine, table), f"{table}: no trigger in the schema built from the models"
    with migrated_copy() as url:
        migrated = create_engine(url)
        try:
            for table in REFUSING_TABLES:
                assert has_refusal_trigger(migrated, table), f"{table}: no trigger after `alembic upgrade heads`"
        finally:
            migrated.dispose()


@pytest.fixture()
def scratch_engine():
    """An empty database of the test's own (KAN-1122): the probe table and its trigger are DDL, which
    in the shared test schema has it rebuilt before the next test (tests/conftest.py)."""

    with scratch_database() as url:
        engine = create_engine(url)
        try:
            yield engine
        finally:
            engine.dispose()


@POSTGRES_SQL
def test_a_column_written_once_is_filled_in_and_then_stays(scratch_engine):
    engine = scratch_engine
    row = uuid.uuid4()
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE append_only_probe (id uuid PRIMARY KEY, open text, once text)"))
        for statement in refuse_changes_sql(
            "append_only_probe", updatable_columns=["open"], write_once_columns=["once"]
        ):
            connection.execute(text(statement))
        connection.execute(text("INSERT INTO append_only_probe (id) VALUES (:id)"), {"id": row})
        connection.execute(text("UPDATE append_only_probe SET open = 'a'"))
        connection.execute(text("UPDATE append_only_probe SET once = 'b'"))
        connection.execute(text("UPDATE append_only_probe SET open = 'c', once = 'b'"))
    for value in ("other", None):
        assert_update_refused(engine, "append_only_probe", row, "once", value)
    assert_delete_refused(engine, "append_only_probe", row)


@POSTGRES_SQL
def test_every_declared_trigger_reads_alike_in_the_test_schema_and_the_migrated_one(engine):
    """The names alone would not tell a migration that forgot a column."""

    bodies = text("SELECT proname, prosrc FROM pg_proc WHERE proname = ANY(:names)")
    names = {"names": [f"{table}_refuse_change" for table in REFUSING_TABLES]}

    def read(of) -> dict[str, str]:
        with of.connect() as connection:
            return {name: body for name, body in connection.execute(bodies, names)}

    with migrated_copy() as url:
        migrated = create_engine(url)
        try:
            assert read(migrated) == read(engine)
        finally:
            migrated.dispose()


@POSTGRES_SQL
def test_a_raw_update_and_delete_are_refused_and_only_named_columns_may_change(scratch_engine):
    engine = scratch_engine
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE append_only_probe (id uuid PRIMARY KEY, fixed text, open text)"))
        for statement in refuse_changes_sql("append_only_probe", updatable_columns=["open"]):
            connection.execute(text(statement))
    try:
        row = uuid.uuid4()
        with engine.begin() as connection:
            connection.execute(
                text("INSERT INTO append_only_probe (id, fixed, open) VALUES (:id, 'a', 'b')"), {"id": row}
            )
        assert_update_refused(engine, "append_only_probe", row, "fixed", "changed")
        assert_delete_refused(engine, "append_only_probe", row)
        with engine.begin() as connection:  # the named column may change, and nothing else moved
            connection.execute(text("UPDATE append_only_probe SET open = 'c' WHERE id = :id"), {"id": row})
            assert connection.execute(text("SELECT fixed, open FROM append_only_probe")).one() == ("a", "c")
        with engine.begin() as connection:  # the downgrade takes the refusal away
            for statement in allow_changes_sql("append_only_probe"):
                connection.execute(text(statement))
            connection.execute(text("DELETE FROM append_only_probe WHERE id = :id"), {"id": row})
    finally:
        with engine.begin() as connection:
            connection.execute(text("DROP TABLE IF EXISTS append_only_probe"))
            connection.execute(text("DROP FUNCTION IF EXISTS append_only_probe_refuse_change()"))
