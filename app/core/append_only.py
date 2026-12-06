"""What nobody may change is refused by the database (ADR-276).

A rule like «an answer is never changed» held only in the services: a direct UPDATE or
DELETE in the database left no trace. This helper writes the DDL of a Postgres trigger that
refuses UPDATE and DELETE on one table — or UPDATE of every column but the named ones — for
use in a migration's `upgrade()`, and the DDL that takes it away again for its `downgrade()`.

It is applied by the ticket that owns each table (ADR-276 (2)), twice and alike: the
migration calls `refuse_changes`, and the model declares `refuse_changes_on(Model.__table__)`
so a schema built from the models (the test harness's `create_all`) carries the same trigger.
`REFUSING_TABLES` lists every declared table; a test proves each refuses on the test schema
and on the migrated one (`tests/core/test_append_only.py`). Postgres is the lane of
record (rule 9): the SQLite fast lane carries no trigger, so `refuse_changes` and
`allow_changes` do nothing there, and a test of the refusal runs on Postgres only
(`tests/append_only_support.py`).

TRUNCATE is not refused: it is what the test harness empties the tables with, and no
service issues it.

Written as if it were an external package (rule 8): it names no bounded context.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

from sqlalchemy import DDL, Table, event, text
from sqlalchemy.engine import Connection

# The SQLSTATE the trigger raises: «integrity constraint violation — restrict violation»,
# what a refused change of a protected row is. A test or a log reads it by this code.
REFUSED_SQLSTATE = "23001"

# Every table a model declared with `refuse_changes_on`: name → the columns an UPDATE may change.
REFUSING_TABLES: dict[str, tuple[str, ...]] = {}

_IDENTIFIER = re.compile(r"^[a-z_][a-z0-9_]*$")


def _identifier(name: str) -> str:
    """Table and column names are written into DDL, so only plain lower-case identifiers pass."""

    if not _IDENTIFIER.match(name) or len(name) > 40:
        raise ValueError(f"not a plain identifier: {name!r}")
    return name


def _function_name(table: str) -> str:
    return f"{table}_refuse_change"


def _trigger_name(table: str) -> str:
    return f"trg_{table}_refuse_change"


def refuse_changes_sql(table: str, *, updatable_columns: Sequence[str] = ()) -> list[str]:
    """The statements that make `table` refuse every DELETE, and every UPDATE that changes a
    column other than `updatable_columns` (none: every UPDATE is refused, even one that sets a
    column to the value it has)."""

    table = _identifier(table)
    columns = [_identifier(column) for column in updatable_columns]
    if columns:
        kept = ", ".join(f"'{column}'" for column in columns)
        update_check = (
            f"IF (to_jsonb(OLD) - ARRAY[{kept}]) IS DISTINCT FROM (to_jsonb(NEW) - ARRAY[{kept}]) THEN "
            f"RAISE EXCEPTION '% on {table} is refused: its rows are never changed (ADR-276)', TG_OP "
            f"USING ERRCODE = '{REFUSED_SQLSTATE}'; END IF; RETURN NEW;"
        )
    else:
        update_check = (
            f"RAISE EXCEPTION '% on {table} is refused: its rows are never changed (ADR-276)', TG_OP "
            f"USING ERRCODE = '{REFUSED_SQLSTATE}';"
        )
    function = _function_name(table)
    return [
        (
            f"CREATE OR REPLACE FUNCTION {function}() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN "
            f"IF TG_OP = 'DELETE' THEN RAISE EXCEPTION '% on {table} is refused: its rows are never changed "
            f"(ADR-276)', TG_OP USING ERRCODE = '{REFUSED_SQLSTATE}'; END IF; {update_check} END $$"
        ),
        f"DROP TRIGGER IF EXISTS {_trigger_name(table)} ON {table}",
        (
            f"CREATE TRIGGER {_trigger_name(table)} BEFORE UPDATE OR DELETE ON {table} "
            f"FOR EACH ROW EXECUTE FUNCTION {function}()"
        ),
    ]


def allow_changes_sql(table: str) -> list[str]:
    """The statements that take the refusal of `table` away again (a migration's downgrade)."""

    table = _identifier(table)
    return [
        f"DROP TRIGGER IF EXISTS {_trigger_name(table)} ON {table}",
        f"DROP FUNCTION IF EXISTS {_function_name(table)}()",
    ]


def refuse_changes(connection: Connection, table: str, *, updatable_columns: Sequence[str] = ()) -> None:
    """Install the refusal on Postgres (from a migration: `refuse_changes(op.get_bind(), ...)`).
    Does nothing on another dialect: SQLite proves nothing (ADR-276 (4))."""

    if connection.dialect.name != "postgresql":
        return
    for statement in refuse_changes_sql(table, updatable_columns=updatable_columns):
        connection.execute(text(statement))


def allow_changes(connection: Connection, table: str) -> None:
    if connection.dialect.name != "postgresql":
        return
    for statement in allow_changes_sql(table):
        connection.execute(text(statement))


def refuse_changes_on(table: Table, *, updatable_columns: Sequence[str] = ()) -> None:
    """Declare the refusal on a model's table, so `create_all` installs the trigger on Postgres
    after creating the table — the same statements the migration runs."""

    columns = tuple(updatable_columns)
    REFUSING_TABLES[table.name] = columns
    for statement in refuse_changes_sql(table.name, updatable_columns=columns):
        event.listen(table, "after_create", DDL(statement.replace("%", "%%")).execute_if(dialect="postgresql"))
