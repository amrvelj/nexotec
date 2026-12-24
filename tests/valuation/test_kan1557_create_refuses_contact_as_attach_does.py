"""KAN-1557: `POST /v1/valuations` with a `contactId` refuses a do-not-contact and a merged contact
exactly as «Kontakt zuordnen» does (KAN-928): the same two reasons and the same details, from one
function (`services/valuation.py::attachable_contact`). Before, the create only read the contact
in the group and stored it, so the contact «Kontakt zuordnen» refuses was accepted when it was
picked in «Bewertung erstellen». A tightening of `POST /v1/valuations`.
"""

import uuid

from sqlalchemy import func, select

from app.contact.models.contact import ContactLifecycleStatus
from app.valuation.models.valuation import Valuation
from tests.sales.test_sales_lifecycle_reservation import _contact
from tests.token_support import dealer_group_of
from tests.valuation.test_kan928_valuation_contact_attach import _attach, _headers, _token, _walk_in_valuation
from tests.vin_support import unique_vin


def _create(client, token: str, contact_id: uuid.UUID):
    body = {
        "vin": unique_vin(),
        "vehicleMake": "VW",
        "vehicleModel": "Golf",
        "finalOffer": "7000.00",
        "contactId": str(contact_id),
    }
    return client.post("/v1/valuations", json=body, headers=_headers(token))


def _valuations(db_session, tenant_id: uuid.UUID) -> int:
    db_session.expire_all()
    return db_session.scalar(select(func.count(Valuation.id)).where(Valuation.tenant_id == tenant_id))


def test_a_do_not_contact_contact_is_refused_at_creation_as_at_attach(client, db_session):
    tenant_id = uuid.uuid4()
    token, _ = _token(tenant_id)
    walk_in = _walk_in_valuation(db_session, tenant_id)
    contact = _contact(db_session, dealer_group_of(str(tenant_id)))
    contact.lifecycle_status = ContactLifecycleStatus.DO_NOT_CONTACT
    db_session.commit()

    created = _create(client, token, contact.id)
    attached = _attach(client, token, walk_in, contact.id)

    assert created.status_code == 409, created.text
    assert created.json()["error"]["details"] == {
        "reason": "contact_do_not_contact",
        "contactNumber": contact.contact_number,
    }
    assert attached.status_code == 409, attached.text
    assert created.json()["error"]["details"] == attached.json()["error"]["details"]
    assert _valuations(db_session, tenant_id) == 1  # the walk-in only: nothing was created


def test_a_merged_contact_is_refused_at_creation_naming_the_contact_it_was_merged_into(client, db_session):
    tenant_id = uuid.uuid4()
    token, _ = _token(tenant_id)
    group_id = dealer_group_of(str(tenant_id))
    walk_in = _walk_in_valuation(db_session, tenant_id)
    survivor = _contact(db_session, group_id)
    merged = _contact(db_session, group_id)
    merged.lifecycle_status = ContactLifecycleStatus.MERGED
    merged.duplicate_of_contact_id = survivor.id
    db_session.commit()

    created = _create(client, token, merged.id)
    attached = _attach(client, token, walk_in, merged.id)

    assert created.status_code == 409, created.text
    assert created.json()["error"]["details"] == {
        "reason": "contact_merged",
        "mergedIntoContactId": str(survivor.id),
    }
    assert created.json()["error"]["details"] == attached.json()["error"]["details"]
    assert _valuations(db_session, tenant_id) == 1


def test_a_live_contact_still_passes_and_another_groups_contact_is_still_404(client, db_session):
    tenant_id = uuid.uuid4()
    token, _ = _token(tenant_id)
    live = _contact(db_session, dealer_group_of(str(tenant_id)))
    foreign = _contact(db_session, uuid.uuid4())

    created = _create(client, token, live.id)
    assert created.status_code == 201, created.text
    assert created.json()["contactId"] == str(live.id)

    assert _create(client, token, foreign.id).status_code == 404
