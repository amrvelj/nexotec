"""KAN-1641 (FR-UI-08; ADR-NEW-1641): a cancelled contract is found by its number.

Cancelling a contract made from an offer gives the deal's one row back to the offer (KAN-409; Anto,
2026-10-21, option A), and the row drops the contract's number. The contract is still there, so its
whole number finds it on its own list (`GET /v1/sales/contracts?number=`), which is what the global
search (⌘K) asks beside the deals. The Sales list keeps one row per deal."""

import uuid

import pytest

from app.core.auth import AccessRole, create_access_token
from app.sales.models.offer import OfferStatus
from app.sales.services.contract import cancel_contract, create_contract
from app.sales.services.deal_projection import upsert_deal_projection
from app.sales.services.offer import create_offer
from tests.token_support import dealer_group_of

ACTOR = uuid.uuid4()


def _get(client, tenant_id: uuid.UUID, path: str, **params) -> list[dict]:
    token = create_access_token(
        user_id=uuid.uuid4(), tenant_id=tenant_id, group_id=dealer_group_of(str(tenant_id)),
        roles=frozenset({AccessRole.SALES}),
    )
    response = client.get(f"/v1/sales/{path}", params=params, headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200, response.text
    return response.json()["items"]


def _cancelled(db, tenant_id: uuid.UUID):
    """An offer with a buyer and a car, and the contract made from it and cancelled again."""

    offer = create_offer(db, tenant_id=tenant_id, actor_id=ACTOR)
    offer.contact_label, offer.vehicle_label = "Anna Meier", "VW Golf 1.5 TSI"
    contract = create_contract(db, tenant_id=tenant_id, offer=offer, actor_id=ACTOR)
    contract = cancel_contract(db, contract=contract, reason="financing fell through", actor_id=ACTOR)
    return offer, contract


def test_a_cancelled_contract_made_from_an_offer_is_found_by_its_whole_number(client, db_session):
    tenant = uuid.uuid4()
    offer, contract = _cancelled(db_session, tenant)
    _cancelled(db_session, tenant)

    for number in (contract.contract_number, contract.contract_number.lower(), f" {contract.contract_number} "):
        (hit,) = _get(client, tenant, "contracts", number=number, limit=1)
        assert (hit["id"], hit["status"]) == (str(contract.id), "cancelled")
        assert (hit["contractNumber"], hit["offerNumber"]) == (contract.contract_number, offer.offer_number)
        assert (hit["contactLabel"], hit["vehicleLabel"]) == ("Anna Meier", "VW Golf 1.5 TSI")


def test_the_sales_list_keeps_one_row_and_it_is_the_offers(client, db_session):
    """By either number. Until KAN-1788 (Anto, 2026-12-27) the cancelled contract's found no row here."""

    tenant = uuid.uuid4()
    offer, contract = _cancelled(db_session, tenant)
    offer.status = OfferStatus.OPEN
    upsert_deal_projection(db_session, offer=offer)
    db_session.commit()

    for number in (offer.offer_number, contract.contract_number):
        (row,) = _get(client, tenant, "deals", draftByNumber="true", q=number)
        assert (row["entityType"], row["number"], row["contractId"]) == ("offer", offer.offer_number, None)


def test_the_first_contract_is_still_found_when_the_offer_was_contracted_again(client, db_session):
    tenant = uuid.uuid4()
    offer, first = _cancelled(db_session, tenant)
    second = create_contract(db_session, tenant_id=tenant, offer=offer, actor_id=ACTOR)

    assert [hit["status"] for hit in _get(client, tenant, "contracts", number=first.contract_number)] == ["cancelled"]
    assert [hit["status"] for hit in _get(client, tenant, "contracts", number=second.contract_number)] == ["pending"]


@pytest.mark.parametrize(
    "part", [lambda n: n[:-1], lambda n: n[2:], lambda n: n.replace("-", "_"), lambda n: "%"],
    ids=["without its last figure", "without its prefix", "an underscore", "a percent sign"],
)
def test_a_part_of_the_number_finds_nothing_and_no_letter_is_a_wildcard(client, db_session, part):
    tenant = uuid.uuid4()
    _, contract = _cancelled(db_session, tenant)

    assert _get(client, tenant, "contracts", number=part(contract.contract_number)) == []


def test_another_betriebs_contract_is_not_found(client, db_session):
    _, contract = _cancelled(db_session, uuid.uuid4())

    assert _get(client, uuid.uuid4(), "contracts", number=contract.contract_number) == []


@pytest.mark.parametrize("params", [{}, {"number": ""}, {"number": "  "}])
def test_without_a_number_the_list_is_as_before(client, db_session, params):
    tenant = uuid.uuid4()
    _, contract = _cancelled(db_session, tenant)

    assert [hit["id"] for hit in _get(client, tenant, "contracts", **params)] == [str(contract.id)]
