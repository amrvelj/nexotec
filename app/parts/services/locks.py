"""Parts' advisory transaction locks, one of each per Betrieb (KAN-963). No-op on SQLite (the
fast lane, ADR-011), which serialises writers itself.

- `lock_master_data`: every write of a unit, an article group or a reason takes it first, and
  so does the copy of the starting set — a name check, a delete's «in use» check and the
  marker's «copied once» cannot race another writer of the same Betrieb.
"""

import hashlib
import uuid

from sqlalchemy import text
from sqlalchemy.orm import Session


def _lock(db: Session, name: str) -> None:
    if db.get_bind().dialect.name != "postgresql":
        return
    digest = hashlib.sha256(name.encode()).digest()
    db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": int.from_bytes(digest[:8], "big", signed=True)})


def lock_master_data(db: Session, dealership_id: uuid.UUID) -> None:
    _lock(db, f"parts.master_data:{dealership_id}")
