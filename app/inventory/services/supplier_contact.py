"""The contact a purchase, an order or a purchase draft names as its supplier, checked in the group
(KAN-465; KAN-1265 PR 9a and PR 13a). One place for the refusals: `services/purchase.py` books with it
(and re-exports it under its old name), `services/stock_order.py` and `services/purchase_draft.py` check
with it, needing no supplier role."""

import uuid

from sqlalchemy.orm import Session

from app.contact.public import SupplierContact, supplier_contact
from app.core.errors import UnprocessableEntityError
from app.platform.public import DealershipSummary


def supplier_contact_or_422(
    db: Session, *, dealership: DealershipSummary, contact_id: uuid.UUID, role_required: bool, field: str
) -> SupplierContact:
    """KAN-465: the contact a booking names as its supplier, read through
    contact.public (contacts are group-scoped, ADR-014). Another group's
    contact is refused as one that does not exist (rule 7); `field` is the
    request field the 422 names.

    KAN-1262 (ADR-380 (4); Anto, 2026-12-10): for the booking
    (`role_required`) only a business must hold the supplier role. A private
    seller stays a plain contact, with any role or none (KAN-1280), and is
    booked as he is, under the same three-column pattern. KAN-1265 PR 9a: the
    order's «Bestellt bei» needs no role at all (`services/stock_order.py`)."""

    contact = supplier_contact(db, group_id=dealership.dealer_group_id, contact_id=contact_id)
    if contact is None:
        raise UnprocessableEntityError(
            "The supplier is not a contact of this business.",
            details={"reason": "supplier_contact_unknown", "field": field},
        )
    if contact.merged:
        raise UnprocessableEntityError(
            "The supplier was merged into another contact — book with that one.",
            details={"reason": "supplier_contact_merged", "field": field},
        )
    if role_required and contact.is_business and not contact.holds_supplier_role:
        raise UnprocessableEntityError(
            "The supplier is a business without the supplier role — give it the role first.",
            details={"reason": "supplier_role_missing", "field": "supplierContactId"},
        )
    return contact
