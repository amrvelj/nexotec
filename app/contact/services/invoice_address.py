"""The address an invoice to a contact goes to (KAN-964 criterion 7; Anto, 2026-12-08, D2 = A).

The workshop's package at «Rechnungsbereit» keeps the invoice recipient's address as it is at
that moment: his **billing** address when he has a usable one, else his **domicile** address;
neither → none (the package then says «keine Adresse» and «Rechnungsbereit» warns). Contacts'
D-20 left «the billing-address question» to invoicing; this is that answer, read here so the
rule has one home.

«Usable» is the projections' definition (`_is_usable_row`: not closed, not «do not use»); of a
type, the primary row, else the oldest usable one — as the contact's `address` projection picks
its domicile row. Handed out as plain values (ADR-162), never the mapped row. SELECTs only.

It hands out personal data, so it checks the group itself (KAN-1098, rule 7): the contact is read
through `contact_common.get_contact_or_404` in the caller's group, and another group's contact, or
none, is 404 (never 403, never «keine Adresse») — whatever order a caller reads things in.
`invoice_recipient` hands the caller that same read as a `ContactRef` beside the address, so a
caller that needs both (the workshop's «Rechnungsbereit») reads the contact once (KAN-1099).

`domicile_address` (KAN-1329) is the other question: where the contact lives, for the offer and the
Kaufvertrag, which name the buyer by his domicile (D-20), never by a billing address.
"""

from __future__ import annotations

import dataclasses
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.contact.models.contact import AddressType, ContactAddress
from app.contact.services import contact_common
from app.contact.services.contact_common import _is_usable_row
from app.contact.services.contact_refs import ContactRef, _contact_ref
from app.contact.services.projections import primary_of_type

# The order of preference (D2 = A): the billing address, then the domicile.
_PREFERENCE = (AddressType.BILLING, AddressType.DOMICILE)


@dataclasses.dataclass(frozen=True)
class InvoiceAddress:
    """A postal address as a document prints it, and which of the contact's addresses it is."""

    kind: str  # "billing" | "domicile"
    street: str
    house_number: str
    line2: str | None
    postal_code: str
    locality: str
    canton: str | None
    country: str

    def as_dict(self) -> dict[str, str | None]:
        return {
            "kind": self.kind,
            "street": self.street,
            "houseNumber": self.house_number,
            "line2": self.line2,
            "postalCode": self.postal_code,
            "locality": self.locality,
            "canton": self.canton,
            "country": self.country,
        }


@dataclasses.dataclass(frozen=True)
class InvoiceRecipient:
    """The invoice recipient as read in the caller's group, and where an invoice to it goes."""

    contact: ContactRef
    address: InvoiceAddress | None


def invoice_recipient(db: Session, *, group_id: uuid.UUID, contact_id: uuid.UUID) -> InvoiceRecipient:
    """The contact in `group_id` (404 otherwise, rule 7) and its invoice address (D2 = A), on one
    read of the contact."""

    contact = contact_common.get_contact_or_404(db, group_id, contact_id)
    return InvoiceRecipient(contact=_contact_ref(contact), address=_address_of(db, contact.id))


def invoice_address(db: Session, *, group_id: uuid.UUID, contact_id: uuid.UUID) -> InvoiceAddress | None:
    """The contact's billing address if usable, else his domicile address, else None (D2 = A);
    a contact not of `group_id`, or none, is 404."""

    return invoice_recipient(db, group_id=group_id, contact_id=contact_id).address


def domicile_address(db: Session, *, group_id: uuid.UUID, contact_id: uuid.UUID) -> InvoiceAddress | None:
    """The contact's usable domicile address, or None (KAN-1329, D-20: a sales document names the
    buyer by his domicile; `has_usable_domicile_address` is the confirmation gate over the same
    rows). A contact not of `group_id`, or none, is 404 (rule 7)."""

    contact = contact_common.get_contact_or_404(db, group_id, contact_id)
    return _address_of(db, contact.id, preference=(AddressType.DOMICILE,))


def _address_of(
    db: Session, contact_id: uuid.UUID, *, preference: tuple[AddressType, ...] = _PREFERENCE
) -> InvoiceAddress | None:
    rows = [
        row
        for row in db.scalars(
            select(ContactAddress)
            .where(ContactAddress.contact_id == contact_id)
            .order_by(ContactAddress.created_at, ContactAddress.id)
        )
        if _is_usable_row(row)
    ]
    for kind in preference:
        row = primary_of_type(rows, "address_type", kind)
        if row is None:
            continue
        return InvoiceAddress(
            kind=kind.value,
            street=row.address_street,
            house_number=row.address_house_number,
            line2=row.address_line2,
            postal_code=row.address_postal_code,
            locality=row.address_locality,
            canton=row.address_canton,
            country=row.address_country,
        )
    return None
