"""KAN-1098: `contact.public.invoice_address` hands out a postal address, so it checks the group
itself (rule 7) — the way `message_recipient._contact_in_group` does, on the row the caller already
read — instead of relying on its caller's order of reads. Another group's contact, or none, is 404
(never 403, never «keine Adresse»)."""

from __future__ import annotations

import uuid

import pytest

from app.contact.public import invoice_address
from app.core.errors import NotFoundError
from tests.aftersales.service_order_support import make_contact
from tests.identity_support import create_dealership
from tests.token_support import dealer_group_of


class _Group:
    """What `make_contact` needs of a Betrieb: its group."""

    def __init__(self, dealership_id: uuid.UUID) -> None:
        self.group_id = dealer_group_of(dealership_id)


@pytest.fixture
def two_groups(client):
    return _Group(uuid.UUID(create_dealership(client))), _Group(uuid.UUID(create_dealership(client)))


def test_the_contacts_own_group_reads_its_address(db_session, two_groups):
    ours, _theirs = two_groups
    contact = make_contact(db_session, ours)  # type: ignore[arg-type]

    address = invoice_address(db_session, group_id=ours.group_id, contact_id=contact.id)

    assert address is not None
    assert (address.kind, address.street, address.locality) == ("domicile", "Industriestrasse", "Wallisellen")


def test_another_groups_contact_is_404_and_its_address_is_not_handed_out(db_session, two_groups):
    ours, theirs = two_groups
    assert ours.group_id != theirs.group_id
    contact = make_contact(db_session, theirs)  # type: ignore[arg-type]

    with pytest.raises(NotFoundError):
        invoice_address(db_session, group_id=ours.group_id, contact_id=contact.id)


def test_an_unknown_contact_is_404(db_session, two_groups):
    ours, _theirs = two_groups

    with pytest.raises(NotFoundError):
        invoice_address(db_session, group_id=ours.group_id, contact_id=uuid.uuid4())
