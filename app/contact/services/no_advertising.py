"""«Keine Werbung» on a contact (KAN-1683, ADR-NEW-1683).

The person objected to advertising. The mark belongs to every contact, not
to the customer role (KAN-464 Q1: consent is no customer data), and to the
whole dealer group like the contact itself (ADR-014). It refuses every
marketing send (`message_recipient.py`) and no transactional one.

**The mark is the time it was set** (`contact.no_advertising_at`) with who
set it (`no_advertising_by_id`), so the mark and its day cannot disagree.
Both are written here only, never taken from a client: a yes to a service
reminder counts only when it is younger than the mark (KAN-1546), so a day
somebody could type would decide what may be sent.

- It is set on the contact's page, or on the create form for somebody who
  objects at the counter (KAN-951: the create form is the edit form).
- Setting a mark that is already set keeps its day and its person: ticking
  again is no new objection. Removing it clears both; setting it again is a
  new objection with a new day. The audit row holds the three values before
  and after, so a removed mark's day and person stay in the History.
- **A merge** leaves the survivor marked when either contact was. When both
  were, the later day stays with its person: the more protective one, since
  it lets fewer earlier yeses count.
"""

import uuid
from typing import Any

from sqlalchemy.orm import Session

from app.contact.models.contact import Contact
from app.core.audit import record_audit_event
from app.core.base import utcnow
from app.platform.public import get_group_display_labels

FIELD = "no_advertising"


def _snapshot(contact: Contact) -> dict[str, Any]:
    """The mark as an audit row keeps it (snake_case, like the PATCH's keys)."""

    at, by_id = contact.no_advertising_at, contact.no_advertising_by_id
    return {
        FIELD: contact.no_advertising,
        "no_advertising_at": at.isoformat() if at is not None else None,
        "no_advertising_by_id": str(by_id) if by_id is not None else None,
    }


def set_mark(contact: Contact, marked: bool, *, actor_id: uuid.UUID) -> tuple[dict[str, Any], dict[str, Any]]:
    """Sets or removes the mark; the audit values before and after, both empty
    when nothing changed. The caller holds the contact row's lock, bumps the
    version, audits and commits."""

    if marked == contact.no_advertising:
        return {}, {}
    before = _snapshot(contact)
    contact.no_advertising_at = utcnow() if marked else None
    contact.no_advertising_by_id = actor_id if marked else None
    return before, _snapshot(contact)


def carry_to_survivor(
    db: Session,
    *,
    duplicate: Contact,
    target: Contact,
    actor_id: uuid.UUID,
    acting_dealership_id: uuid.UUID | None,
    reason: str,
) -> bool:
    """The merge's part (the module docstring's rule). True when the duplicate
    held the mark, so the merge's audit row names it. The survivor gets an
    audit row of its own when its mark changed; the duplicate's tombstone
    keeps its own (history), as with the blocks (KAN-843).

    Called under both contact-row locks, after `_carry_blocks` re-read both
    rows under them."""

    if duplicate.no_advertising_at is None:
        return False
    if target.no_advertising_at is not None and target.no_advertising_at >= duplicate.no_advertising_at:
        return True
    before = _snapshot(target)
    target.no_advertising_at = duplicate.no_advertising_at
    target.no_advertising_by_id = duplicate.no_advertising_by_id
    target.updated_by = actor_id
    target.version += 1
    record_audit_event(
        db,
        entity_type="contact",
        entity_id=target.id,
        tenant_id=target.group_id,
        action="update",
        actor_id=actor_id,
        acting_dealership_id=acting_dealership_id,
        before=before,
        after=_snapshot(target),
        reason=reason,
    )
    return True


def labels_by_contact(
    db: Session, contacts: list[Contact], *, group_id: uuid.UUID, dealership_id: uuid.UUID
) -> dict[uuid.UUID, dict[str, str]]:
    """Contact id → the read model's `no_advertising_by_label`, for every mark
    in `contacts` whose person has a name here, group-scoped (ADR-093): a
    sister Betrieb's user has none while the group's read is off. One query
    for a page of contacts, none when no contact on it is marked."""

    set_by = {contact.id: contact.no_advertising_by_id for contact in contacts if contact.no_advertising_by_id}
    if not set_by:
        return {}
    _dealerships, users = get_group_display_labels(
        db, group_id=group_id, dealership_id=dealership_id, dealership_ids=set(), user_ids=set(set_by.values())
    )
    return {
        contact_id: {"no_advertising_by_label": users[user_id]}
        for contact_id, user_id in set_by.items()
        if user_id in users
    }
