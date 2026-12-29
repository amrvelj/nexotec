"""KAN-1516 (build slice 10, decision O-5; ADR-515): the contacts that fit a typed person.

The advisor who matches an online booking sees the person the visitor typed — an e-mail, a phone
and a name — beside the contacts that fit (slice 10, section 3.5 «Matching»): a contact with the
same e-mail or the same phone first, then one with the same name. An exact hit is picked
beforehand, so he confirms with one click; where the typed details point at more than one contact
none is picked and he chooses (check 1136: two contacts that share the phone pick nobody).

Group-wide, as the contact search is (ADR-014): the contact is the group's, so a contact a sister
Betrieb created fits too. A caller of another group gets nothing. A staff read only: it is never
reachable from a public route, and nothing here writes (O-4: a visitor never causes a write in
Contact).

**Which contact is picked** (ADR-515): the one contact whose e-mail equals the typed one; where no
contact has that e-mail (or none was typed), the one contact whose phone equals the typed one. A
typed e-mail that two contacts carry picks nobody, whatever the phone says, and so does a phone two
contacts carry. A name alone never picks: two people can share a name.
"""

from __future__ import annotations

import uuid
from typing import Any, Literal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.contact.models.contact import (
    Contact,
    ContactEmail,
    ContactLifecycleStatus,
    ContactPhone,
    ContactType,
)
from app.contact.services.contact_search import _primary_contact_maps
from app.core.text_collation import sort_by_text
from app.core.validators import normalise_phone

MatchedOn = Literal["email", "phone", "name"]

# A phone of fewer digits names nobody: «123» would fit every number that ends so.
_MIN_PHONE_DIGITS = 7
# The advisor reads the candidates in one look; a longer list is a search, not a match.
CANDIDATE_LIMIT = 10


def _clean(value: str | None) -> str:
    return " ".join((value or "").split()).lower()


def _contacts_with_email(db: Session, *, group_id: uuid.UUID, email: str) -> set[uuid.UUID]:
    if not email:
        return set()
    return set(
        db.scalars(
            select(ContactEmail.contact_id)
            .join(Contact, Contact.id == ContactEmail.contact_id)
            .where(
                ContactEmail.group_id == group_id,
                Contact.group_id == group_id,
                Contact.lifecycle_status != ContactLifecycleStatus.MERGED,
                func.lower(ContactEmail.email_address) == email,
            )
        ).all()
    )


def _contacts_with_phone(db: Session, *, group_id: uuid.UUID, phone: str) -> set[uuid.UUID]:
    if len(phone) < _MIN_PHONE_DIGITS:
        return set()
    return set(
        db.scalars(
            select(ContactPhone.contact_id)
            .join(Contact, Contact.id == ContactPhone.contact_id)
            .where(
                ContactPhone.group_id == group_id,
                Contact.group_id == group_id,
                Contact.lifecycle_status != ContactLifecycleStatus.MERGED,
                ContactPhone.phone_normalised == phone,
            )
        ).all()
    )


def _contacts_with_name(db: Session, *, group_id: uuid.UUID, first_name: str, last_name: str) -> set[uuid.UUID]:
    """A person of the same first and last name, case and spacing aside. Both must be typed: a
    last name alone is a search («Meier»), not a fit."""

    if not first_name or not last_name:
        return set()
    return set(
        db.scalars(
            select(Contact.id).where(
                Contact.group_id == group_id,
                Contact.lifecycle_status != ContactLifecycleStatus.MERGED,
                Contact.contact_type == ContactType.INDIVIDUAL,
                func.lower(func.trim(Contact.first_name)) == first_name,
                func.lower(func.trim(Contact.last_name)) == last_name,
            )
        ).all()
    )


def candidates_for_typed_person(
    db: Session,
    *,
    group_id: uuid.UUID,
    email: str | None,
    phone: str | None,
    first_name: str | None,
    last_name: str | None,
) -> tuple[list[dict[str, Any]], uuid.UUID | None]:
    """The contacts of the caller's group that fit the typed person, and the one picked beforehand
    (or None). E-mail and phone hits come first, then name hits; within each, by name."""

    typed_email = _clean(email)
    typed_phone = normalise_phone(phone)
    by_email = _contacts_with_email(db, group_id=group_id, email=typed_email)
    by_phone = _contacts_with_phone(db, group_id=group_id, phone=typed_phone)
    by_name = _contacts_with_name(db, group_id=group_id, first_name=_clean(first_name), last_name=_clean(last_name))

    picked: uuid.UUID | None = None
    if by_email:
        picked = next(iter(by_email)) if len(by_email) == 1 else None
    elif len(by_phone) == 1:
        picked = next(iter(by_phone))

    ids = by_email | by_phone | by_name
    if not ids:
        return [], None
    contacts = db.scalars(select(Contact).where(Contact.id.in_(ids), Contact.group_id == group_id)).all()
    phones, emails = _primary_contact_maps(db, list(ids))
    rows: list[dict[str, Any]] = []
    for contact in contacts:
        matched_on: list[MatchedOn] = []
        if contact.id in by_email:
            matched_on.append("email")
        if contact.id in by_phone:
            matched_on.append("phone")
        if contact.id in by_name:
            matched_on.append("name")
        rows.append(
            {
                "id": contact.id,
                "contact_number": contact.contact_number,
                "contact_type": contact.contact_type,
                "first_name": contact.first_name,
                "last_name": contact.last_name,
                "company_name": contact.company_name,
                "primary_phone": phones.get(contact.id),
                "primary_email": emails.get(contact.id),
                "lifecycle_status": contact.lifecycle_status,
                "matched_on": matched_on,
            }
        )
    rows = sort_by_text(db, rows, key=lambda r: f"{r['last_name'] or r['company_name'] or ''} {r['first_name'] or ''}")
    # Stable sorts: the picked one first, then e-mail or phone hits, then name hits.
    rows.sort(key=lambda r: r["matched_on"] == ["name"])
    rows.sort(key=lambda r: r["id"] != picked)
    return rows[:CANDIDATE_LIMIT], picked
