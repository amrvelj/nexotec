"""Worktime's advisory transaction lock, one per Betrieb (KAN-1872). No-op on SQLite, which
serialises writers itself (ADR-011).

`lock_settings`: every write of a break or a template takes it first, so a name check and the
move of «Vollzeit» from one template to another cannot race a second writer of the same Betrieb.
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
