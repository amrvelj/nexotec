"""The contact read-model projections (ADR-067) — the phone, e-mail and address
columns, tags, contact groups and roles — computed on read and never stored (split
from contact.py, KAN-617), and the one phone a workshop advisor calls
(`contact_phone_to_call`), resolved by the same per-type rule (`primary_of_type`).
"""

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.contact.models.contact import (
    AddressType,
    ContactAddress,
    ContactEmail,
    ContactPhone,
    ContactTag,
    EmailType,
    PhoneType,
)
from app.contact.schemas.contact import (
    ContactAddressRead,
)
from app.contact.services.contact_common import _is_usable_row
from app.contact.services.contact_groups import contact_groups_by_contact
from app.contact.services.roles import roles_by_contact

_EMPTY_PROJECTIONS: dict[str, Any] = {
    "phone_mobile": None,
    "phone_landline": None,
    "phone_work": None,
    "email": None,
    "email_secondary": None,
    "address": None,
    "tags": [],
    "contact_groups": [],
    "roles": [],
}


def primary_of_type(rows: list[Any], type_column: str, type_value: Any) -> Any | None:
    """The per-type rule of the projections (PRD-Contacts FR-23 §2, ADR-067): among
    `rows` — already only the usable ones, ordered by created_at — those of the
    type, the one flagged primary, else the oldest, else None. The one copy: the
    contact list's phone columns and the workshop order's phone read it alike."""

    of_type = [r for r in rows if getattr(r, type_column) == type_value]
    return next((r for r in of_type if r.is_primary), of_type[0] if of_type else None)


def compute_contact_projections(db: Session, contact_id: uuid.UUID) -> dict[str, Any]:
    """Single-contact form of compute_contact_projections_batch — for the
    get/create/update/merge endpoints, which only ever need one contact's
    projections at a time.
    """

    return compute_contact_projections_batch(db, [contact_id]).get(contact_id, dict(_EMPTY_PROJECTIONS))


def compute_contact_projections_batch(db: Session, contact_ids: list[uuid.UUID]) -> dict[uuid.UUID, dict[str, Any]]:
    """The six read-model projections (ADR-067), computed here and never
    stored: phoneMobile/phoneLandline/phoneWork, email, emailSecondary,
    address (primary domicile). Only a USABLE row (not closed, not
    do-not-use) is eligible — same definition FR-03 uses.

    Per-type resolution (PRD-Contacts FR-23 §2, the prototype's
    `NX.chPrimary`): among the usable rows of a type, the one flagged
    primary; failing that, the OLDEST one by created_at; failing that,
    null. The write path re-elects a primary when one is closed / flagged
    / deleted (KAN-46), so the oldest-row fallback only carries a
    type-group whose rows history left unflagged — but it must, because a
    working number must never render as an empty column.

    `email` / `emailSecondary` (FR-23 §3): `email` is the resolved
    `personal` row, or the resolved `work` row when there is no usable
    personal one — a business contact typically has no personal address,
    and Finance needs the work one. `emailSecondary` is the resolved
    `work` row, suppressed when it is the same row `email` resolved to.

    Batched — one query per table for the whole set of contact_ids, not one
    per contact — same N+1-avoidance reasoning as _primary_contact_maps,
    since the grid renders these as flat columns for a whole page of rows.

    The billing-with-fallback-to-domicile variant the brief describes for
    document rendering is a document-rendering concern (WP-6b/WP-6c), not a
    contact-record concern — this returns the plain domicile projection
    only.
    """

    if not contact_ids:
        return {}

    def _usable(rows: list[Any]) -> list[Any]:
        return [r for r in rows if _is_usable_row(r)]

    def _group_by_contact(rows: list[Any]) -> dict[uuid.UUID, list[Any]]:
        grouped: dict[uuid.UUID, list[Any]] = {}
        for row in rows:
            grouped.setdefault(row.contact_id, []).append(row)
        return grouped

    # Ordered by created_at so the "oldest usable row" fallback below is
    # deterministic and matches _fixup_single_primary's own tie-break.
    phones_by_contact = _group_by_contact(
        _usable(
            list(
                db.scalars(
                    select(ContactPhone)
                    .where(ContactPhone.contact_id.in_(contact_ids))
                    .order_by(ContactPhone.created_at)
                ).all()
            )
        )
    )
    emails_by_contact = _group_by_contact(
        _usable(
            list(
                db.scalars(
                    select(ContactEmail)
                    .where(ContactEmail.contact_id.in_(contact_ids))
                    .order_by(ContactEmail.created_at)
                ).all()
            )
        )
    )
    addresses_by_contact = _group_by_contact(
        _usable(
            list(
                db.scalars(
                    select(ContactAddress)
                    .where(ContactAddress.contact_id.in_(contact_ids))
                    .order_by(ContactAddress.created_at)
                ).all()
            )
        )
    )
    tags_by_contact: dict[uuid.UUID, list[str]] = {}
    for row in db.scalars(select(ContactTag).where(ContactTag.contact_id.in_(contact_ids))).all():
        tags_by_contact.setdefault(row.contact_id, []).append(row.tag)

    contact_groups = contact_groups_by_contact(db, contact_ids)
    roles = roles_by_contact(db, contact_ids)

    result: dict[uuid.UUID, dict[str, Any]] = {}
    for contact_id in contact_ids:
        phones = phones_by_contact.get(contact_id, [])
        emails = emails_by_contact.get(contact_id, [])
        addresses = addresses_by_contact.get(contact_id, [])
        phone_mobile = primary_of_type(phones, "phone_type", PhoneType.MOBILE)
        phone_landline = primary_of_type(phones, "phone_type", PhoneType.LANDLINE)
        phone_work = primary_of_type(phones, "phone_type", PhoneType.WORK)
        email_personal = primary_of_type(emails, "email_type", EmailType.PERSONAL)
        email_work = primary_of_type(emails, "email_type", EmailType.WORK)
        email_row = email_personal or email_work
        email_secondary_row = email_work if email_work is not email_row else None
        address_domicile = primary_of_type(addresses, "address_type", AddressType.DOMICILE)
        result[contact_id] = {
            "phone_mobile": phone_mobile.phone_e164 if phone_mobile else None,
            "phone_landline": phone_landline.phone_e164 if phone_landline else None,
            "phone_work": phone_work.phone_e164 if phone_work else None,
            "email": email_row.email_address if email_row else None,
            "email_secondary": email_secondary_row.email_address if email_secondary_row else None,
            "address": ContactAddressRead.model_validate(address_domicile) if address_domicile else None,
            "tags": sorted(tags_by_contact.get(contact_id, [])),
            "contact_groups": contact_groups.get(contact_id, []),
            "roles": roles.get(contact_id, []),
        }
    return result


def contact_phone_to_call(db: Session, contact_id: uuid.UUID) -> str | None:
    """KAN-1334: the one phone a workshop advisor calls the customer on, by the projections'
    own rule (ADR-067, `compute_contact_projections_batch`): only a usable number (not closed,
    not «Nicht verwenden»), per type the primary, else the oldest — the mobile first, then the
    landline, then the work number; None without one. One SELECT of the contact's phones, not
    the six projections, so the order read stays flat.

    It takes a bare `contact_id` and checks no group: the caller must hand in a
    contact it already holds under its own tenant scope (the order's contact, read
    through the order's tenant-scoped row), never an id from a path or a body
    (`.claude/rules/contact.md`)."""

    rows = [
        row
        for row in db.scalars(
            select(ContactPhone).where(ContactPhone.contact_id == contact_id).order_by(ContactPhone.created_at)
        ).all()
        if _is_usable_row(row)
    ]
    for phone_type in (PhoneType.MOBILE, PhoneType.LANDLINE, PhoneType.WORK):
        chosen = primary_of_type(rows, "phone_type", phone_type)
        if chosen is not None:
            return chosen.phone_e164
    return None
