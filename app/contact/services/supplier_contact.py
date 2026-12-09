"""A contact as Stock's purchase booking reads it — its supplier (KAN-465).

PRD-Stock: a stock item's `supplier` is a reference + label; Anto settled on
2026-10-26 that it points at a contact with the supplier role (KAN-464), and
on 2026-11-21 (option A) that every new booking names one. Stock never reads
this context's tables: it calls `supplier_contact` (contact.public), which
answers with plain values.

The VAT-registration prefill (PRD-Stock, fiktiver Vorsteuerabzug): a contact
whose VAT status someone confirmed (KAN-295) says it; an unconfirmed «yes» is
taken too (KAN-1066: it is never a default); otherwise an unconfirmed private
individual is not VAT-registered and an unconfirmed business is unknown (None),
so the booking user decides. The purchase dialog applies the same rule to the
contact it shows (`supplierVatPrefill`, frontend), and the booking audits a
departure from it.

Parts reads the same contact (KAN-963; slice 2, section 3.2; ADR-267): for Parts a
supplier is a **business** contact holding the role (Anto, 2026-12-04, ruling 199 —
a private person who sold the garage a car holds the role for Stock's booking and
is no parts supplier), so `SupplierContact` says whether the contact is a business,
and `list_supplier_businesses` hands the group's business contacts that hold the
role today, by name and in pages — what Parts' suppliers list lays its own rows beside.
"""

import dataclasses
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.contact.models.contact import Contact, ContactLifecycleStatus, ContactRole, ContactRoleAssignment, ContactType
from app.contact.services import contact_common, contact_search
from app.contact.services.contact_refs import contact_display_name, get_contact_or_404


@dataclasses.dataclass(frozen=True)
class SupplierContact:
    id: uuid.UUID
    label: str
    holds_supplier_role: bool
    merged: bool
    # True / False read from the contact; None when nobody can tell (an
    # unconfirmed business).
    vat_registered_prefill: bool | None
    # KAN-963: a parts supplier is a business contact (ruling 199).
    is_business: bool = False


@dataclasses.dataclass(frozen=True)
class SupplierBusiness:
    """A business contact holding the supplier role, as Parts' suppliers list reads it."""

    id: uuid.UUID
    label: str


@dataclasses.dataclass(frozen=True)
class SupplierBusinessPage:
    items: list[SupplierBusiness]
    next_cursor: str | None
    # Exact below the count threshold, «at least» above it — as the contacts list counts.
    total: int
    total_is_estimate: bool


def vat_registered_prefill(*, contact_type: ContactType, vat_registered: bool, vat_status_confirmed: bool) -> bool | None:
    if vat_status_confirmed:
        return vat_registered
    # KAN-1066 (Anto, 2026-12-09, option 1): «MwSt-pflichtig = yes» is never a default, so
    # someone stated it: it prefills even unconfirmed. A wrong tick only skips the notional
    # input tax deduction (Art. 28a MWSTG), the safe direction. An unconfirmed «no» is the
    # default and says nothing.
    if vat_registered:
        return True
    if contact_type == ContactType.INDIVIDUAL:
        return False
    return None


def supplier_contact(db: Session, *, group_id: uuid.UUID, contact_id: uuid.UUID) -> SupplierContact | None:
    """The contact `contact_id` names in `group_id`, or None when it names
    none there (another group's included, rule 7). SELECTs only."""

    contact = db.get(Contact, contact_id)
    if contact is None or contact.group_id != group_id:
        return None
    ref = get_contact_or_404(db, group_id, contact_id)
    holds = (
        db.scalar(
            select(ContactRoleAssignment.id).where(
                ContactRoleAssignment.contact_id == contact_id,
                ContactRoleAssignment.role == ContactRole.SUPPLIER,
                ContactRoleAssignment.valid_to.is_(None),
            )
        )
        is not None
    )
    return SupplierContact(
        id=contact.id,
        label=contact_display_name(ref),
        holds_supplier_role=holds,
        merged=contact.lifecycle_status == ContactLifecycleStatus.MERGED,
        vat_registered_prefill=vat_registered_prefill(
            contact_type=contact.contact_type,
            vat_registered=contact.vat_registered,
            vat_status_confirmed=contact.vat_status_confirmed,
        ),
        is_business=contact.contact_type == ContactType.BUSINESS,
    )


def list_supplier_businesses(
    db: Session, *, group_id: uuid.UUID, limit: int, cursor: str | None
) -> SupplierBusinessPage:
    """A page of the business contacts of `group_id` that hold the supplier role today, by
    name; a merged contact is left out (its survivor stands for it). Paged like every list
    (ruling 199 makes it every company the group ever bought from, a car included): `cursor`
    is what the page before returned, never built by the caller. SELECTs only; the
    group-scoped read itself is `contact_search.businesses_holding_role`."""

    rows, next_cursor, total, total_is_estimate = contact_search.businesses_holding_role(
        db, group_id=group_id, role=ContactRole.SUPPLIER, limit=limit, cursor=cursor
    )
    return SupplierBusinessPage(
        items=[
            SupplierBusiness(id=row.id, label=contact_common.contact_display_name(row)) for row in rows
        ],
        next_cursor=next_cursor,
        total=total,
        total_is_estimate=total_is_estimate,
    )
