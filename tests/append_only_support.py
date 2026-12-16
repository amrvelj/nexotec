"""ADR-276's test helper: proves with raw SQL that the database refuses a change.

`app.core.append_only` installs the trigger; these assert it holds — an UPDATE or DELETE
written straight against the table, past every service, raises the refusal's SQLSTATE and
leaves the row as it was. Postgres only: the SQLite lane carries no trigger (rule 9).
"""

from __future__ import annotations

import contextlib
import uuid
from collections.abc import Iterator

import pytest
from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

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


@contextlib.contextmanager
def past_the_refusal(session: Session, table: str) -> Iterator[None]:
    """KAN-1170: a test that must write a row the trigger refuses (a reconciliation probe seeding
    the wrong state) writes it inside this block. On Postgres it silences the table's user
    triggers for the block, in the session's transaction; the SQLite lane carries no trigger
    (rule 9), so there it does nothing and the test runs on both lanes. Never for a service:
    only a test seeds a state the database refuses (ADR-276)."""

    on_postgres = session.get_bind().dialect.name == "postgresql"
    if on_postgres:
        session.execute(text(f"ALTER TABLE {table} DISABLE TRIGGER USER"))
    # A failing block leaves the transaction aborted: re-enabling there would raise and hide the
    # test's own error, and the rollback that follows undoes the DISABLE anyway (DDL is transactional).
    yield
    if on_postgres:
        session.execute(text(f"ALTER TABLE {table} ENABLE TRIGGER USER"))
