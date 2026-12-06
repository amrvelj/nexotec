"""ADR-276's test helper: proves with raw SQL that the database refuses a change.

`app.core.append_only` installs the trigger; these assert it holds — an UPDATE or DELETE
written straight against the table, past every service, raises the refusal's SQLSTATE and
leaves the row as it was. Postgres only: the SQLite lane carries no trigger (rule 9).
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import DBAPIError

from app.core.append_only import REFUSED_SQLSTATE


def _refused(engine: Engine, statement: str, **params: object) -> None:
    with engine.connect() as connection:
        with pytest.raises(DBAPIError) as raised:
            connection.execute(text(statement), params)
        connection.rollback()
    sqlstate = getattr(raised.value.orig, "sqlstate", None)
    assert sqlstate == REFUSED_SQLSTATE, f"refused with {sqlstate!r}, not ADR-276's {REFUSED_SQLSTATE}: {raised.value}"
    assert "is refused" in str(raised.value)


def assert_update_refused(engine: Engine, table: str, row_id: uuid.UUID, column: str, value: object) -> None:
    """A raw UPDATE of `column` on the row is refused."""

    _refused(engine, f"UPDATE {table} SET {column} = :value WHERE id = :id", value=value, id=row_id)


def assert_delete_refused(engine: Engine, table: str, row_id: uuid.UUID) -> None:
    """A raw DELETE of the row is refused, and the row is still there."""

    _refused(engine, f"DELETE FROM {table} WHERE id = :id", id=row_id)
    with engine.connect() as connection:
        assert connection.execute(text(f"SELECT count(*) FROM {table} WHERE id = :id"), {"id": row_id}).scalar() == 1


def has_refusal_trigger(engine: Engine, table: str) -> bool:
    with engine.connect() as connection:
        return bool(
            connection.execute(
                text("SELECT count(*) FROM pg_trigger WHERE tgname = :name AND NOT tgisinternal"),
                {"name": f"trg_{table}_refuse_change"},
            ).scalar()
        )
