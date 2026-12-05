"""Parts' advisory transaction locks, one of each per Betrieb (KAN-963). No-op on SQLite (the
fast lane, ADR-011), which serialises writers itself.

- `lock_master_data`: every write of a unit, an article group or a reason takes it first, and
  so does the copy of the starting set — a name check, a delete's «in use» check and the
  marker's «copied once» cannot race another writer of the same Betrieb.
- `lock_supplier_contact`: one per contact, whatever the Betrieb. A write of a supplier's
  parts data and the consumer `parts.contact_merged` both take it before they read anything
  (the pattern of Stock's `supplier_lock.py`, KAN-465): a write that holds it first commits
  before the consumer reads, and the consumer moves its row; a consumer that holds it first
  ran after the merge committed, so the waiting write reads the contact merged and is
  refused. It comes before every row lock on both sides.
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


def lock_supplier_contact(db: Session, contact_id: uuid.UUID) -> None:
    _lock(db, f"parts.supplier_contact:{contact_id}")
