"""KAN-1262 (ADR-380 (4); Anto, 2026-12-10): a private seller in a normal
purchase stays a plain contact.

The booking takes a private individual as the seller without the supplier
role, with any role or none (KAN-1280), and stores the reference and label
as for any seller (the three-column pattern). A business still needs the
role (`test_kan465_supplier_contact.py`). The booking gives no role and
removes none: a private seller who got the supplier role before keeps it.
"""

import uuid

import pytest
from sqlalchemy import select

from app.contact.models.contact import ContactRoleAssignment
from app.inventory.models.stock_item import LifecycleStatus
from tests.inventory.test_inventory_purchase import _make_dealership
from tests.inventory.test_kan465_supplier_contact import _audits, _book, _item
from tests.stock_support import supplier_contact


def _open_roles(db_session, contact_id: uuid.UUID) -> set[str]:
    rows = db_session.scalars(
        select(ContactRoleAssignment).where(
            ContactRoleAssignment.contact_id == contact_id, ContactRoleAssignment.valid_to.is_(None)
        )
    ).all()
    return {row.role.value for row in rows}


@pytest.mark.parametrize(
    "roles",
    [(), ("customer",), ("supplier",), ("customer", "supplier")],
    ids=["no-role", "customer", "supplier-from-before", "both"],
)
def test_a_private_seller_is_booked_with_whatever_roles_he_holds(db_session, roles):
    dealership = _make_dealership(db_session)
    item = _item(db_session, dealership)
    seller = supplier_contact(db_session, tenant_id=dealership.id, name="Peter Graf", roles=roles)

    booked = _book(db_session, item, seller)

    assert (booked.supplier_contact_id, booked.supplier_label) == (seller, "Peter Graf")
    assert booked.supplier_label_refreshed_at is not None
    assert booked.lifecycle_status == LifecycleStatus.IN_STOCK
    (row,) = _audits(db_session, item.id, "purchase_booked")
    assert (row.after["supplierContactId"], row.after["supplierLabel"]) == (str(seller), "Peter Graf")
    # Exit criteria 1 and 4: the booking gives no role and takes none away.
    assert _open_roles(db_session, seller) == set(roles)


def test_a_business_with_the_supplier_role_is_booked_as_before(db_session):
    dealership = _make_dealership(db_session)
    item = _item(db_session, dealership)
    business = supplier_contact(db_session, tenant_id=dealership.id, name="Auto Zentrum Aarau AG", business=True)

    booked = _book(db_session, item, business, vat_registered=True)

    assert (booked.supplier_contact_id, booked.supplier_label) == (business, "Auto Zentrum Aarau AG")
    assert _open_roles(db_session, business) == {"supplier"}
