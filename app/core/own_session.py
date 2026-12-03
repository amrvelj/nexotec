"""KAN-893 (ADR-047): the session of its own that a write opens to commit its work whatever the
caller does next — an audit row of a plate read, the provider gateway's call log, a step of a
cross-context write.

It is opened on the **Engine** behind the caller's session, never on `db.get_bind()` itself.
When the caller's session is bound to a Connection already in a transaction, `get_bind()` is that
Connection, and a session opened on it joins the caller's transaction (SQLAlchemy 2.0's
`join_transaction_mode="conservative_savepoint"`): its commit commits nothing and the caller's
rollback discards its work. The Engine hands the own session a connection of its own, so its
commit is durable — as it already is for every engine-bound caller (`app.db.SessionLocal`).

Same settings as `SessionLocal`: no autoflush, no expiry on commit.
`tests/architecture/test_own_sessions_bind_the_engine.py` keeps every own session on this door.
"""

from __future__ import annotations

from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker


def own_bind(db: Session) -> Engine:
    """The Engine behind `db` — `Engine.engine` is the Engine itself, `Connection.engine` its Engine."""

    return db.get_bind().engine


def own_session(db: Session) -> Session:
    """A session of its own on the Engine behind `db`; use it as a context manager."""

    return Session(bind=own_bind(db), autoflush=False, expire_on_commit=False)


def own_session_factory(db: Session) -> sessionmaker[Session]:
    """A factory of own sessions on the Engine behind `db` (for code that opens several)."""

    return sessionmaker(bind=own_bind(db), autoflush=False, autocommit=False, expire_on_commit=False)
