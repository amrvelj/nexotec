"""Valuation's side of a contact merge (KAN-945; the pattern of Sales'
KAN-185 and Aftersales' KAN-837, ADR-047).

The contact context merges and publishes `contact.merged` in its own
transaction; it writes nothing of valuation's. Valuation's consumer
(`valuation.contact_merged`, `app/valuation/consumers.py`) moves every
valuation naming the duplicate to the survivor, with the survivor's label
(rule 2's three columns), in its own transaction with its processed-event
row (rule 6). A failure is redelivered on the outbox's backoff and
dead-lettered with its alert after the last attempt; the nightly valuation
reconciliation reports a valuation still naming a contact merged longer ago
than outbox lag.

Before KAN-945 nothing moved them: a valuation made for a walk-in's duplicate
kept the duplicate after the merge, Contact 360 of the survivor did not show
it, and «Offerte aus dieser Bewertung erstellen» handed Sales a merged
contact, which Sales refuses.

A valuation's figures, status and carry rows are not touched: only its
contact changes, as «Kontakt zuordnen» changes only that. Audited per row
(`valuation_contact_merged`, before/after `contactId`).

The race with «Kontakt zuordnen» is closed as Sales' KAN-657 and Stock's
KAN-465 close theirs: both sides take one transaction-scoped Postgres
advisory lock per contact, `valuation.contact:<contact id>`, owned by
valuation, before any row lock. An attach that holds it first commits before
the consumer reads, and the consumer moves its valuation; a consumer that
holds it first ran after the merge committed, so the waiting attach then
reads the contact merged and is refused (409 `contact_merged`).
"""

import hashlib
import uuid

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.core.base import utcnow
from app.valuation.models.valuation import Valuation


def lock_valuation_contact(db: Session, contact_id: uuid.UUID | None) -> None:
    """Re-entrant within a transaction; a no-op on SQLite (the fast lane,
    ADR-011), which serialises writers itself."""

    if contact_id is None or db.get_bind().dialect.name != "postgresql":
        return
    digest = hashlib.sha256(f"valuation.contact:{contact_id}".encode()).digest()
    db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": int.from_bytes(digest[:8], "big", signed=True)})


def repoint_merged_contact_valuations(
    db: Session,
    *,
    duplicate_id: uuid.UUID,
    target_id: uuid.UUID,
    target_label: str | None,
) -> list[uuid.UUID]:
    """Moves every valuation naming `duplicate_id` to `target_id` — a
    contact is group-scoped (ADR-014), so these are valuations of that
    group's dealerships, each staying with its own dealership. `target_label` is None only when the survivor could not
    be read in the group (a chain that left it): the rows still move and
    keep the label they had. Flushes only; the consumer's `consume_once`
    commits it with the processed-event row. A second run finds nothing
    left to move. Returns the ids moved."""

    if duplicate_id == target_id:
        return []
    valuations = list(
        db.scalars(
            select(Valuation)
            .where(Valuation.contact_id == duplicate_id)
            .order_by(Valuation.id)
            .with_for_update()
        )
    )
    now = utcnow()
    for valuation in valuations:
        valuation.contact_id = target_id
        if target_label is not None:
            valuation.contact_label = target_label
            valuation.contact_label_refreshed_at = now
        valuation.version += 1
        record_audit_event(
            db,
            entity_type="valuation",
            entity_id=valuation.id,
            tenant_id=valuation.tenant_id,
            action="valuation_contact_merged",
            actor_id=None,
            before={"contactId": str(duplicate_id)},
            after={"contactId": str(target_id)},
            reason=f"contact {duplicate_id} merged into {target_id}",
        )
    db.flush()
    return [valuation.id for valuation in valuations]
