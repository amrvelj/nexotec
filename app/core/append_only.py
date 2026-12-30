"""What nobody may change is refused by the database (ADR-276).

A rule like «an answer is never changed» held only in the services: a direct UPDATE or
DELETE in the database left no trace. This helper writes the DDL of a Postgres trigger that
refuses UPDATE and DELETE on one table — or UPDATE of every column but the named ones — for
use in a migration's `upgrade()`, and the DDL that takes it away again for its `downgrade()`.
A `write_once_columns` one may be filled in while it is NULL and is never changed or emptied after
(KAN-1876).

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

**A door** (KAN-1012, ADR-364): a table whose one sanctioned rewrite runs through one function (the
audit log's redaction, ADR-121) is declared with `door=<name>`. Then every DELETE and every
UPDATE is refused, except an UPDATE of the `updatable_columns` while that function holds the
door open — `door_opened(db, <name>)`, a setting local to the transaction, closed again when
the block ends. It guards against mistakes and raw scripts, not against a database owner,
who can drop the trigger as well.

Written as if it were an external package (rule 8): it names no bounded context.
"""

from __future__ import annotations

import contextlib
import re
from collections.abc import Iterator, Sequence

from sqlalchemy import DDL, Table, event, text
from sqlalchemy.engine import Connection
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

# The SQLSTATE the trigger raises: «integrity constraint violation — restrict violation»,
# what a refused change of a protected row is. A test or a log reads it by this code.
REFUSED_SQLSTATE = "23001"

# Every table a model declared with `refuse_changes_on`: name → the columns an UPDATE may change,
# those written once among them.
REFUSING_TABLES: dict[str, tuple[str, ...]] = {}
# The declared tables whose updatable columns change only through a door: name → the door.
DOORS: dict[str, str] = {}

_IDENTIFIER = re.compile(r"[a-z_][a-z0-9_]*")


def _identifier(name: str) -> str:
    """Table and column names are written into DDL, so only plain lower-case identifiers pass."""

    if not _IDENTIFIER.fullmatch(name) or len(name) > 40:
        raise ValueError(f"not a plain identifier: {name!r}")
    return name


def _function_name(table: str) -> str:
    return f"{table}_refuse_change"


def _trigger_name(table: str) -> str:
    return f"trg_{table}_refuse_change"


def door_setting(door: str) -> str:
    """The transaction-local setting that holds `door` open."""

    return f"nexotec.door_{_identifier(door)}"


def refuse_changes_sql(
    table: str,
    *,
    updatable_columns: Sequence[str] = (),
    write_once_columns: Sequence[str] = (),
    door: str | None = None,
) -> list[str]:
    """The statements that make `table` refuse every DELETE, and every UPDATE that changes a
    column other than `updatable_columns` (none: every UPDATE is refused, even one that sets a
    column to the value it has) or one of `write_once_columns` that is no longer NULL. With `door`, an UPDATE is refused too unless the door is open
    (`door_opened`); open, it may still change only what it could without one."""

    table = _identifier(table)
    once = [_identifier(column) for column in write_once_columns]
    columns = [*(_identifier(column) for column in updatable_columns), *once]
    if door is not None and not columns:
        raise ValueError("a door opens nothing without updatable_columns")
    refusal = (
        f"RAISE EXCEPTION '% on {table} is refused: its rows are never changed (ADR-276)', TG_OP "
        f"USING ERRCODE = '{REFUSED_SQLSTATE}';"
    )
    door_check = (
        f"IF coalesce(current_setting('{door_setting(door)}', true), '') <> 'open' THEN {refusal} END IF; "
        if door is not None
        else ""
    )
    once_check = "".join(
        f"IF OLD.{column} IS NOT NULL AND NEW.{column} IS DISTINCT FROM OLD.{column} THEN "
        f"RAISE EXCEPTION '% on {table} is refused: {column} is written once (ADR-276)', TG_OP "
        f"USING ERRCODE = '{REFUSED_SQLSTATE}'; END IF; "
        for column in once
    )
    if columns:
        kept = ", ".join(f"'{column}'" for column in columns)
        update_check = (
            f"{door_check}"
            f"IF (to_jsonb(OLD) - ARRAY[{kept}]) IS DISTINCT FROM (to_jsonb(NEW) - ARRAY[{kept}]) THEN "
            f"RAISE EXCEPTION '% on {table} is refused: its rows are never changed (ADR-276)', TG_OP "
            f"USING ERRCODE = '{REFUSED_SQLSTATE}'; END IF; {once_check}RETURN NEW;"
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


def refuse_changes(
    connection: Connection,
    table: str,
    *,
    updatable_columns: Sequence[str] = (),
    write_once_columns: Sequence[str] = (),
    door: str | None = None,
) -> None:
    """Install the refusal on Postgres (a migration passes its own connection).
    Does nothing on another dialect: SQLite proves nothing (ADR-276 (4))."""

    if connection.dialect.name != "postgresql":
        return
    for statement in refuse_changes_sql(
        table, updatable_columns=updatable_columns, write_once_columns=write_once_columns, door=door
    ):
        connection.execute(text(statement))


def allow_changes(connection: Connection, table: str) -> None:
    if connection.dialect.name != "postgresql":
        return
    for statement in allow_changes_sql(table):
        connection.execute(text(statement))


def refuse_changes_on(
    table: Table,
    *,
    updatable_columns: Sequence[str] = (),
    write_once_columns: Sequence[str] = (),
    door: str | None = None,
) -> None:
    """Declare the refusal on a model's table, so `create_all` installs the trigger on Postgres
    after creating the table — the same statements the migration runs."""

    columns = tuple(updatable_columns)
    REFUSING_TABLES[table.name] = (*columns, *write_once_columns)
    if door is not None:
        DOORS[table.name] = door
    for statement in refuse_changes_sql(
        table.name, updatable_columns=columns, write_once_columns=write_once_columns, door=door
    ):
        event.listen(table, "after_create", DDL(statement.replace("%", "%%")).execute_if(dialect="postgresql"))


@contextlib.contextmanager
def door_opened(db: Session, door: str) -> Iterator[None]:
    """Hold `door` open for the block, in `db`'s transaction (Postgres; elsewhere nothing). The
    writes that need it must reach the database inside the block: flush there. Closed at the
    block's end; a failed transaction closes it by its rollback."""

    name = door_setting(door)
    if db.get_bind().dialect.name != "postgresql":
        yield
        return
    statement = text("SELECT set_config(:name, :value, true)")
    db.execute(statement, {"name": name, "value": "open"})
    try:
        yield
    finally:
        # A statement refused inside the block aborts the transaction, which then refuses this one
        # too; nothing more is written in it until its rollback, and the rollback closes the door.
        with contextlib.suppress(SQLAlchemyError):
            db.execute(statement, {"name": name, "value": ""})
