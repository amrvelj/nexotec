"""Worktime's advisory transaction lock, one per Betrieb (KAN-1872). No-op on SQLite, which
serialises writers itself (ADR-011).

`lock_settings`: every write of a break, a template, an absence category or an absence takes it first,
so a name check, the move of «Vollzeit» from one template to another, the look for an overlapping absence
and a category's deactivation cannot race a second writer of the same Betrieb. One lock for all of them:
they are rare, short, and never wait for each other in two orders. It comes before any row lock.
"""

import hashlib
import uuid

from sqlalchemy import text
from sqlalchemy.orm import Session


def lock_settings(db: Session, dealership_id: uuid.UUID) -> None:
    if db.get_bind().dialect.name != "postgresql":
        return
    digest = hashlib.sha256(f"worktime.settings:{dealership_id}".encode()).digest()
    db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": int.from_bytes(digest[:8], "big", signed=True)})
