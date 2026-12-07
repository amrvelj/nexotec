"""Valuation's consumers of other contexts' facts (rule 6: each idempotent by
`eventId` through `app/core/consumer.py`'s processed-events table).

- `contact.merged` as `valuation.contact_merged` (KAN-945): the duplicate's
  valuations move to the survivor (`services/contact_merge.py`).
"""

import logging
import uuid

from sqlalchemy.orm import Session

from app.contact.public import get_contact_or_404, resolve_live_contact_id
from app.core.errors import NotFoundError
from app.core.merge_chain import locked_end_of_chain
from app.core.outbox_model import OutboxMessage
from app.valuation.services.contact_label import resolve_contact_label
from app.valuation.services.contact_merge import lock_valuation_contact, repoint_merged_contact_valuations

logger = logging.getLogger(__name__)

CONTACT_MERGED_CONSUMER = "valuation.contact_merged"


def handle_contact_merged_message(db: Session, message: OutboxMessage) -> None:
    """Delivery is unordered: when X→D is delivered after D→T, the payload's
    survivor D is merged itself by then, so the survivor is re-read from its
    owner (the end of its merge chain), as Sales', Stock's and Aftersales'
    consumers do. A chain that leaves the group or does not end falls back
    to the payload's survivor, and the rows keep their labels. Flushes only;
    `consume_once` commits it with the processed-event row."""

    if message.tenant_id is None:
        raise ValueError(f"contact.merged message {message.id} has no tenant_id.")
    payload = message.payload or {}
    duplicate_id = uuid.UUID(payload["contactId"])
    survivor_id = uuid.UUID(payload["duplicateOfContactId"])
    lock_valuation_contact(db, duplicate_id)
    group_id = message.tenant_id
    # KAN-1001: the end of the chain read again under its lock, so a later
    # merge's consumer cannot pass it before this one has moved its rows.
    target_id = locked_end_of_chain(
        survivor_id,
        resolve_end=lambda start: resolve_live_contact_id(db, group_id=group_id, contact_id=start) or start,
        lock=lambda contact_id: lock_valuation_contact(db, contact_id),
    )
    try:
        label: str | None = resolve_contact_label(get_contact_or_404(db, message.tenant_id, target_id))
    except NotFoundError:
        logger.warning(
            "contact.merged %s: survivor %s is not readable in group %s; valuations move without a new label",
            message.id, target_id, message.tenant_id,
        )
        label = None
    moved = repoint_merged_contact_valuations(db, duplicate_id=duplicate_id, target_id=target_id, target_label=label)
    logger.info("%s: %d valuation(s) moved", CONTACT_MERGED_CONSUMER, len(moved))
