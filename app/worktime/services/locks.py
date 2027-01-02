"""Worktime's two locks, one per Betrieb (KAN-1872) and one per person. Neither does anything on SQLite,
which serialises writers itself (ADR-011).

`lock_settings`: every write of a break, a template, an absence category or an absence takes it first,
so a name check, the move of «Vollzeit» from one template to another, the look for an overlapping absence
and a category's deactivation cannot race a second writer of the same Betrieb. One lock for all of them:
they are rare, short, and never wait for each other in two orders. It comes before any row lock.

`lock_person`: every write of a person's patterns and of their presences holds the person's row, so two
stamps, or a stamp and a correction, come one after the other. Never a second kind of lock for a
person's time.
"""

import hashlib
import uuid

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.worktime.models.person import WorktimePerson


def lock_settings(db: Session, dealership_id: uuid.UUID) -> None:
    if db.get_bind().dialect.name != "postgresql":
        return
    digest = hashlib.sha256(f"worktime.settings:{dealership_id}".encode()).digest()
    db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": int.from_bytes(digest[:8], "big", signed=True)})


def lock_person(db: Session, *, dealership_id: uuid.UUID, user_id: uuid.UUID) -> WorktimePerson | None:
    """The person's row, locked and read afresh; None before their first pattern."""

    return db.scalar(
        select(WorktimePerson)
        .where(WorktimePerson.tenant_id == dealership_id, WorktimePerson.user_id == user_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
