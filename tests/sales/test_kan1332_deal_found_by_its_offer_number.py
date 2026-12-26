"""KAN-1332 (FR-UI-08): an offer is found by its number wherever it stands.

A contract's row carries the number of the offer it was made from, and the search matches it. A
draft never shows on the Sales list (Anto, 2026-10-20) and its search never finds one; the global
search (⌘K) asks with `draftByNumber`, under which a draft is found by its whole number and by
nothing else."""

import uuid

import pytest

from app.core.auth import AccessRole, create_access_token
from app.sales.models.deal import SalesDeal
from app.sales.services.contract import create_contract
from app.sales.services.offer import create_offer
from tests.token_support import dealer_group_of

LIST = "/v1/sales/deals"


def _headers(tenant_id: uuid.UUID) -> dict[str, str]:
    token = create_access_token(
        user_id=uuid.uuid4(), tenant_id=tenant_id, group_id=dealer_group_of(str(tenant_id)),
        roles=frozenset({AccessRole.SALES}),
    )
    return {"Authorization": f"Bearer {token}"}


def _found(client, tenant_id: uuid.UUID, q: str, **params) -> list[dict]:
    response = client.get(LIST, params={"q": q, **params}, headers=_headers(tenant_id))
    assert response.status_code == 200, response.text
    return response.json()["items"]


def _deal(tenant_id: uuid.UUID, number: str, **values) -> SalesDeal:
    row = {"entity_type": "offer", "status": "draft", "offer_number": number, "documents_count": 0, **values}
    return SalesDeal(id=uuid.uuid4(), tenant_id=tenant_id, number=number, **row)


def test_a_contract_is_found_by_the_number_of_the_offer_it_was_made_from(client, db_session):
    tenant = uuid.uuid4()
    offer = create_offer(db_session, tenant_id=tenant, actor_id=uuid.uuid4())
    contract = create_contract(db_session, tenant_id=tenant, offer=offer, actor_id=uuid.uuid4())
    db_session.commit()

    for q in (offer.offer_number, offer.offer_number.lower(), contract.contract_number):
        (hit,) = _found(client, tenant, q)
        assert (hit["entityType"], hit["number"]) == ("contract", contract.contract_number)
        assert hit["offerNumber"] == offer.offer_number


@pytest.mark.parametrize("q", ["Anna Meier", "meier", "Golf 1.5", "vw golf"])
def test_a_contract_made_from_an_offer_is_found_by_its_buyer_and_its_car(client, db_session, q):
    tenant = uuid.uuid4()
    offer = create_offer(db_session, tenant_id=tenant, actor_id=uuid.uuid4())
    offer.contact_label, offer.vehicle_label = "Anna Meier", "VW Golf 1.5 TSI"
    contract = create_contract(db_session, tenant_id=tenant, offer=offer, actor_id=uuid.uuid4())
    db_session.commit()

    assert [hit["number"] for hit in _found(client, tenant, q)] == [contract.contract_number]


def test_a_draft_is_found_by_its_whole_number_when_asked_for(client, db_session):
    tenant = uuid.uuid4()
    db_session.add_all([
        _deal(tenant, "O-000029", contact_label="Anna Meier", vehicle_label="VW Golf"),
        _deal(tenant, "O-000290"),
    ])
    db_session.commit()

    for q in ("O-000029", " o-000029 "):
        (hit,) = _found(client, tenant, q, draftByNumber="true")
        assert (hit["number"], hit["status"]) == ("O-000029", "draft")


@pytest.mark.parametrize("q", ["O-00002", "000029", "O-%", "O_000029", "Meier", "Golf"])
def test_a_draft_is_not_found_by_a_part_of_its_number_nor_by_its_buyer_or_car(client, db_session, q):
    tenant = uuid.uuid4()
    db_session.add(_deal(tenant, "O-000029", contact_label="Anna Meier", vehicle_label="VW Golf"))
    db_session.commit()

    assert _found(client, tenant, q, draftByNumber="true") == []


def test_the_sales_list_never_shows_a_draft_whatever_is_typed(client, db_session):
    tenant = uuid.uuid4()
    db_session.add(_deal(tenant, "O-000029"))
    db_session.commit()

    assert _found(client, tenant, "O-000029") == []
    # The parameter widens a search; without one there is no number to go by.
    for params in ({"draftByNumber": "true"}, {"draftByNumber": "true", "q": ""}, {"draftByNumber": "true", "q": " "}):
        response = client.get(LIST, params=params, headers=_headers(tenant))
        assert response.json()["items"] == []


def test_another_betriebs_draft_and_contract_are_not_found(client, db_session):
    other = uuid.uuid4()
    db_session.add_all([
        _deal(other, "O-000029"),
        _deal(other, "C-000003", entity_type="contract", status="confirmed", offer_number="O-000030"),
    ])
    db_session.commit()

    for q in ("O-000029", "O-000030"):
        assert _found(client, uuid.uuid4(), q, draftByNumber="true") == []


def test_a_wildcard_typed_into_the_search_is_a_letter(client, db_session):
    tenant = uuid.uuid4()
    db_session.add(_deal(tenant, "O-000031", status="open"))
    db_session.commit()

    assert _found(client, tenant, "O_000031") == []
    assert _found(client, tenant, "%") == []
