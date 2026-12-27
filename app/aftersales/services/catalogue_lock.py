"""The one lock every write of a Betrieb's service catalogue takes first: a package (KAN-818), the
copy from a sister Betrieb, and the «Schnellwahl» (KAN-1667)."""

import hashlib
import uuid

from sqlalchemy import text
from sqlalchemy.orm import Session


def lock_catalogue(db: Session, dealership_id: uuid.UUID) -> None:
    """Serialises the Betrieb's catalogue writes until the transaction ends: the name check, and a
    package set inactive against the «Schnellwahl» that would take it."""

    if db.get_bind().dialect.name != "postgresql":
        return
    digest = hashlib.sha256(f"aftersales.service_catalogue:{dealership_id}".encode()).digest()
    db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": int.from_bytes(digest[:8], "big", signed=True)})
